"""Paired client transport. Every route carries the same device-bound messages."""

import asyncio
import json
from contextlib import AsyncExitStack
from time import monotonic
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken

from . import relay, ssh
from .access import Peer
from .connectors.base import ConnectorError, Disconnected


def seal(key: str, value: dict) -> bytes:
    return Fernet(key).encrypt(json.dumps(value, separators=(",", ":")).encode())


def unseal(key: str, data: bytes):
    return json.loads(Fernet(key).decrypt(data, ttl=120))


class RouteError(ConnectorError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class Link:
    """Choose the first verified route and periodically try a shorter one."""

    def __init__(self, peer: Peer):
        self.peer = peer
        self.active = None
        self._last_check = 0
        self._selecting = asyncio.Lock()
        self._forwarding = asyncio.Lock()
        self._stack = AsyncExitStack()
        self._http = httpx.AsyncClient(trust_env=False)
        self._ssh = None

    @property
    def routes(self):
        return ["local", *(["ssh"] if self.peer.ssh_alias else []), *self.peer.servers]

    async def close(self):
        await self._stack.aclose()
        await self._http.aclose()

    async def _client(self, route):
        local = f"http://127.0.0.1:{self.peer.port}"
        if route != "ssh":
            return self._http, local if route == "local" else route
        async with self._forwarding:
            if self._ssh is None:
                path = await self._stack.enter_async_context(
                    ssh.forward(self.peer.ssh_alias, f"127.0.0.1:{self.peer.port}")
                )
                self._ssh = await self._stack.enter_async_context(
                    httpx.AsyncClient(
                        transport=httpx.AsyncHTTPTransport(uds=str(path)), trust_env=False
                    )
                )
            return self._ssh, local

    async def _exchange(self, route, action, params):
        nonce = uuid4().hex
        packet = self.peer.device.bytes + seal(
            self.peer.key, {"nonce": nonce, "action": action, "params": params}
        )
        path = relay.CHANNEL.format(channel=self.peer.channel)
        try:
            client, base = await self._client(route)
            async with client.stream(
                "POST", base + path, content=packet, timeout=httpx.Timeout(115, connect=5)
            ) as response:
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_raw():
                    if len(data) + len(chunk) > relay.MAX_FRAME:
                        raise InvalidToken
                    data.extend(chunk)
            result = unseal(self.peer.key, bytes(data))
            if result.get("reply") != nonce:
                raise InvalidToken
        except (InvalidToken, ssh.SshError, httpx.HTTPError, OSError, ValueError) as error:
            if route == "ssh":
                async with self._forwarding:
                    self._ssh = None
                    await self._stack.aclose()
            raise Disconnected("The session did not confirm the request.") from error
        if "error" in result:
            raise RouteError(result["status"], result["error"])
        return result["data"]

    async def select(self, *, force=False):
        async with self._selecting:
            if self.active and not force and monotonic() - self._last_check < 8:
                return self.active
            for route in self.routes:
                try:
                    async with asyncio.timeout(1 if route == "local" else 5):
                        await self._exchange(route, "ping", {})
                except Disconnected, TimeoutError:
                    continue
                self.active = route
                self._last_check = monotonic()
                return route
            self.active = None
            raise Disconnected("Session offline. Check the host, connection or device access.")

    async def request(self, action, **params):
        route = self.active or await self.select()
        try:
            return await self._exchange(route, action, params)
        except Disconnected:
            if self.active == route:
                self.active = None
            # Reads can follow a new path. A lost acknowledgement must not repeat a write.
            if action in {
                "ping",
                "info",
                "directory",
                "history",
                "activity",
                "models",
                "preview",
                "work",
                "receipt",
                "git",
                "context",
            }:
                return await self._exchange(await self.select(), action, params)
            raise
