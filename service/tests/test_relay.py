import asyncio
import secrets
import socket
from contextlib import asynccontextmanager

import httpx
import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from jet import relay


@asynccontextmanager
async def serve(app, *, listener=None):
    """Exercise the real wire protocol on a private, ephemeral port."""
    with listener or socket.socket() as sock:
        if not listener:
            sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(
            app, access_log=False, log_level="error", ws_max_size=relay.MAX_FRAME
        )
        server = uvicorn.Server(config)
        job = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if job.done():
                        await job
                    await asyncio.sleep(0.01)
            address, port = sock.getsockname()
            yield f"http://{address}:{port}"
        finally:
            server.should_exit = True
            await asyncio.wait_for(job, timeout=5)


@pytest.mark.asyncio
async def test_server_owns_no_session_data_and_correlates_replies():
    key = secrets.token_urlsafe(32)
    path = relay.CHANNEL.format(channel=relay.address(key))
    async with (
        serve(relay.application()) as url,
        httpx.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        assert (await client.get("/health")).json()["service"] == "jet-server"
        assert (await client.post(path, content=b"unknown")).status_code == 404
        ws = url.replace("http", "ws") + path
        with pytest.raises(InvalidStatus):
            async with connect(ws, proxy=None):
                pytest.fail()
        headers = {"Authorization": "Bearer " + key}
        async with connect(ws, additional_headers=headers, proxy=None) as host:
            with pytest.raises(InvalidStatus):
                async with connect(ws, additional_headers=headers, proxy=None):
                    pytest.fail()
            calls = [asyncio.create_task(client.post(path, content=text)) for text in (b"a", b"b")]
            first, second = await host.recv(), await host.recv()
            for frame in (second, first):
                await host.send(frame + b"-ok")
            assert [response.content for response in await asyncio.gather(*calls)] == [
                b"a-ok",
                b"b-ok",
            ]
            pending = asyncio.create_task(client.post(path, content=b"lost"))
            await host.recv()
        assert (await pending).status_code == 503
        assert (await client.post(path, content=b"gone")).status_code == 404
