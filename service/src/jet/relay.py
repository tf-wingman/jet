"""Jet Server. One outbound WebSocket per shared session, no provider credentials."""

import argparse
import asyncio
import hashlib
import re
import secrets
from dataclasses import dataclass, field

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect

# Includes an encrypted 20 MB upload and its transport encoding.
MAX_FRAME = 40 * 1024 * 1024
CHANNEL = "/v1/sessions/{channel}"


def address(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def payload(request: Request) -> bytes:
    data = bytearray()
    async for block in request.stream():
        if len(data) + len(block) > MAX_FRAME - 16:
            raise HTTPException(413)
        data.extend(block)
    return bytes(data)


@dataclass
class Tunnel:
    socket: WebSocket
    pending: dict[bytes, asyncio.Future] = field(default_factory=dict)


def application():
    app = FastAPI(openapi_url=None)
    hosts: dict[str, Tunnel] = {}

    @app.get("/health")
    async def health():
        return {"service": "jet-server", "version": 1}

    @app.websocket(CHANNEL)
    async def host(socket: WebSocket, channel: str):
        # The address in a pairing code cannot be used to register as the host.
        auth = socket.headers.get("authorization", "")
        if (
            not re.fullmatch(r"Bearer [\w-]{43}", auth)
            or address(auth[7:]) != channel
            or channel in hosts
            or "origin" in socket.headers
        ):
            await socket.close(code=1008)
            return
        tunnel = hosts[channel] = Tunnel(socket)
        try:
            await socket.accept()
            while True:
                frame = await socket.receive_bytes()
                reply = tunnel.pending.get(frame[:16])
                if reply and not reply.done():
                    reply.set_result(frame[16:])
        except WebSocketDisconnect, KeyError:
            pass
        finally:
            hosts.pop(channel, None)
            for future in tunnel.pending.values():
                if not future.done():
                    future.set_result(None)

    @app.post(CHANNEL)
    async def exchange(channel: str, request: Request):
        tunnel = hosts.get(channel)
        if not tunnel or "origin" in request.headers:
            raise HTTPException(404)
        if len(tunnel.pending) >= 32:
            raise HTTPException(429)
        key = secrets.token_bytes(16)
        future = tunnel.pending[key] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(120):
                data = await payload(request)
                await tunnel.socket.send_bytes(key + data)
                result = await future
                if not result:
                    raise HTTPException(403 if result == b"" else 503)
                return Response(
                    result,
                    media_type="application/octet-stream",
                    headers={"Cache-Control": "no-store"},
                )
        except TimeoutError, WebSocketDisconnect, RuntimeError, OSError:
            raise HTTPException(503) from None
        finally:
            tunnel.pending.pop(key, None)

    return app


def main():
    parser = argparse.ArgumentParser(description="Relay Jet sessions behind an HTTPS proxy.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=58427)
    args = parser.parse_args()
    uvicorn.run(
        application(),
        host=args.host,
        port=args.port,
        access_log=False,
        ws_max_size=MAX_FRAME,
        ws_per_message_deflate=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
