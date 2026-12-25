"""Only sessions on this account can be shared. A device can access one session per grant."""

import asyncio
from time import monotonic
from uuid import UUID, uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from . import relay, ssh
from .access import Device, Peer, Routes, Servers, Share
from .connectors.base import ConnectorError, Disconnected
from .link import Link, seal, unseal
from .state import Conflict, Target


class Invitation(BaseModel):
    servers: Servers | None = None


class Join(BaseModel):
    code: str = Field(min_length=1, max_length=8192, repr=False)
    name: str = Field(min_length=1, max_length=80)
    ssh_alias: str | None = None


class Sharing:
    def __init__(self, runtime, port, handle):
        self.runtime = runtime
        self.state = runtime.state
        self.port = port
        self.handle = handle
        self.invites = {}
        self.seen = {}
        self.clients = {}
        self.tasks = {}
        self.online = set()
        self._updating = asyncio.Lock()

    def link(self, target):
        if target.id not in self.clients:
            raise Disconnected("Session offline.")
        return self.clients[target.id]

    def active(self, target):
        client = self.clients.get(target.id)
        return client.active if client else None

    async def close(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        await asyncio.gather(*(client.close() for client in self.clients.values()))
        self.clients.clear()
        self.tasks.clear()

    async def refresh(self):
        """Keep one channel per enabled session and server, even with no open thread."""
        async with self._updating:
            await self._refresh()

    async def _refresh(self):
        targets = self.state.active_targets
        for owner in self.invites.keys() - targets.keys():
            self.invites.pop(owner)
        desired = {}
        for target in targets.values():
            if target.share and target.transport == "local":
                for url in target.share.servers:
                    desired[target.id, url] = target.share.secret
            if target.peer:
                desired[target.id, None] = target.peer
        for key in list(self.tasks):
            owner, url = key
            if key in desired and (url or self.clients[owner].peer == desired[key]):
                continue
            task = self.tasks.pop(key)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if not url:
                await self.clients.pop(owner).close()
        for key, value in desired.items():
            if key in self.tasks:
                continue
            owner, url = key
            if url:
                job = self.tunnel(owner, url, value)
            else:
                self.clients[owner] = client = Link(value)
                job = self.monitor(client)
            self.tasks[key] = asyncio.create_task(job)

    async def monitor(self, client):
        while True:
            try:
                await client.select(force=True)
            except Disconnected, ConnectorError:
                client.active = None
            await asyncio.sleep(8)

    async def tunnel(self, owner, url, secret):
        path = relay.CHANNEL.format(channel=relay.address(secret))
        delay = 1
        pending = set()
        while True:
            try:
                async with connect(
                    url.replace("http", "ws", 1) + path,
                    additional_headers={"Authorization": "Bearer " + secret},
                    max_size=relay.MAX_FRAME,
                    compression=None,
                    proxy=None,
                    open_timeout=8,
                ) as socket:
                    self.online.add((owner, url))
                    delay = 1
                    async for data in socket:
                        if not isinstance(data, bytes) or len(data) < 16 or len(pending) >= 32:
                            continue
                        task = asyncio.create_task(self.respond(socket, owner, data))
                        # An accepted operation belongs to the session. Finish recording
                        # its receipt even if this relay goes away before the reply.
                        self.runtime.jobs.add(task)
                        task.add_done_callback(self.runtime.jobs.discard)
                        pending.add(task)
                        task.add_done_callback(pending.discard)
            except WebSocketException, OSError, TimeoutError:
                pass
            finally:
                self.online.discard((owner, url))
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def respond(self, socket, owner, data):
        try:
            reply = await self.exchange(owner, data[16:])
            await socket.send(data[:16] + reply)
        except WebSocketException, OSError:
            pass

    def metadata(self, target):
        return {
            "session_id": str(target.session_id),
            "account": target.account,
            "hostname": target.hostname,
            "label": target.label,
            "provider": target.provider,
            "version": target.version,
            "port": target.port,
        }

    async def exchange(self, owner, packet):
        target = self.state.active_targets.get(owner)
        if not target or target.transport != "local" or not target.share or len(packet) < 17:
            return b""
        device = UUID(bytes=packet[:16])
        grant = target.share.devices.get(device)
        if grant:
            key = grant.key
        else:
            ticket = self.invites.get(owner)
            if not ticket or ticket[0] < monotonic() or ticket[1].device != device:
                return b""
            key = ticket[1].key
        try:
            request = unseal(key, packet[16:])
            action, params, nonce = request["action"], request["params"], UUID(request["nonce"])
            if not isinstance(params, dict) or not isinstance(action, str):
                return b""
        except InvalidToken, TypeError, KeyError, ValueError, AttributeError:
            return b""
        while self.seen and next(iter(self.seen.values())) < monotonic():
            self.seen.pop(next(iter(self.seen)))
        if nonce in self.seen:
            return b""
        self.seen[nonce] = monotonic() + 190
        try:
            if action == "ping":
                data = True
            elif action == "pair" and not grant:
                new = Device(name=params["name"])
                devices = {**target.share.devices, device: new}
                share = target.share.model_copy(update={"devices": devices})
                self.state.save_target(target.model_copy(update={"share": share}))
                self.invites.pop(owner)
                data = {**self.metadata(target), "key": new.key}
            elif not grant:
                return b""
            elif action == "info":
                data = self.metadata(target)
            else:
                data = await self.handle(target, action, params)
            result = {"data": data}
        except HTTPException as error:
            result = {"error": str(error.detail), "status": error.status_code}
        except (ConnectorError, Conflict, ValueError, KeyError, TypeError) as error:
            result = {"error": str(error), "status": getattr(error, "status", 409)}
        except Disconnected, OSError, httpx.HTTPError, ssh.SshError:
            result = {"error": "The coding tool is unavailable on its host.", "status": 503}
        current = self.state.active_targets.get(owner)
        if not current or not current.share or (grant and device not in current.share.devices):
            return b""
        return seal(key, {"reply": nonce.hex, **result})

    async def invite(self, target, servers):
        if target.transport != "local" or target.registration != "enabled":
            raise Conflict("Share an enabled local session on its own host.")
        session_id = await self.runtime.verify(target)
        if self.state.targets.get(target.id) != target:
            raise Conflict("The session changed. Open sharing again.")
        share = (target.share or Share()).model_copy(
            update={"servers": list(dict.fromkeys(servers))}
        )
        self.state.save_target(target.model_copy(update={"session_id": session_id, "share": share}))
        peer = Peer(
            channel=share.channel,
            port=self.port,
            servers=share.servers,
            device=uuid4(),
            key=Fernet.generate_key().decode(),
        )
        self.invites[target.id] = (monotonic() + 600, peer)
        await self.refresh()
        return {"code": peer.invite(), "expires_in": 600, "device": str(peer.device)}

    async def join(self, body):
        invite = Peer.parse(body.code.strip())
        routes = Routes(ssh_alias=body.ssh_alias or None, servers=invite.servers)
        peer = invite.model_copy(update={"ssh_alias": routes.ssh_alias})
        client = Link(peer)
        try:
            result = await client.request("pair", name=body.name)
            peer = Peer.model_validate({**peer.model_dump(), "key": result.pop("key")})
            active = client.active
        finally:
            await client.close()
        target = Target(**result, id=result["session_id"], transport="paired", peer=peer)
        # Preserve the user's existing SSH handle, drafts and command receipts.
        for existing in list(self.state.targets.values()):
            if (
                not existing.session_id
                and existing.provider == target.provider
                and existing.account == target.account
                and existing.hostname == target.hostname
            ):
                session_id = await self.runtime.verify(existing)
                self.state.save_target(existing.model_copy(update={"session_id": session_id}))
        target = self.state.add(target)
        await self.refresh()
        return target.public(active)

    def router(self):
        api = APIRouter()

        def owner(target_id):
            target = self.state.active_targets.get(target_id)
            if not target:
                raise HTTPException(404, "Session unavailable.")
            return target

        @api.post(relay.CHANNEL)
        async def direct(channel: str, request: Request):
            if "origin" in request.headers:
                raise HTTPException(403)
            for target in self.state.active_targets.values():
                if target.share and target.share.channel == channel:
                    reply = await self.exchange(target.id, await relay.payload(request))
                    if reply:
                        return Response(reply, media_type="application/octet-stream")
                    raise HTTPException(403)
            raise HTTPException(404)

        @api.post("/api/v1/pair")
        async def pair(body: Join):
            return await self.join(body)

        @api.post("/api/v1/targets/{target_id}/invite")
        async def invite(target_id: UUID, body: Invitation):
            target = owner(target_id)
            saved = target.share.servers if target.share else []
            return await self.invite(target, saved if body.servers is None else body.servers)

        @api.get("/api/v1/targets/{target_id}/access")
        async def access(target_id: UUID):
            target = owner(target_id)
            devices = target.share.devices if target.share else {}
            ticket = self.invites.get(target_id)
            return {
                "pending": str(ticket[1].device) if ticket and ticket[0] > monotonic() else None,
                "devices": [{"id": str(key), "name": d.name} for key, d in devices.items()],
                "online": [url for key, url in self.online if key == target.id],
            }

        @api.delete("/api/v1/targets/{target_id}/devices/{device}")
        async def revoke(target_id: UUID, device: UUID):
            target = owner(target_id)
            if (ticket := self.invites.get(target_id)) and ticket[1].device == device:
                self.invites.pop(target_id)
                return {"revoked": True}
            if not target.share or device not in target.share.devices:
                raise HTTPException(404, "Device unavailable.")
            devices = dict(target.share.devices)
            devices.pop(device)
            share = target.share.model_copy(update={"devices": devices})
            self.state.save_target(target.model_copy(update={"share": share}))
            return {"revoked": True}

        @api.put("/api/v1/targets/{target_id}/routes")
        async def routes(target_id: UUID, body: Routes):
            target = owner(target_id)
            if target.peer:
                peer = target.peer.model_copy(update=body.model_dump())
                saved = target.model_copy(update={"peer": peer})
            elif target.transport == "local":
                share = (target.share or Share()).model_copy(update={"servers": body.servers})
                self.invites.pop(target_id, None)
                saved = target.model_copy(update={"share": share})
            else:
                raise Conflict("Pair with the Jet service on this session's host first.")
            self.state.save_target(saved)
            await self.refresh()
            return saved.public(self.active(saved))

        return api
