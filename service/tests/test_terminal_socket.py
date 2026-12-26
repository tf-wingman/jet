import json
import socket
from unittest.mock import AsyncMock

import httpx
import pytest
from test_connectors import FixtureTool
from test_relay import serve
from test_sharing import local_client
from test_terminal import until
from test_tools import target
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from jet.connectors import CONNECTORS
from jet.server import application
from jet.state import State


@pytest.mark.asyncio
async def test_one_use_desktop_login_routes_to_fixed_panel_and_resolves_native_reference(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    local = state.add(target())
    (ref,) = state.remember_threads([{"target": str(local.id), "id": "native?x=1"}])
    path = tmp_path / "jet.sock"
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("Jet")
    app = application(state, tmp_path, 3355, path)
    async with (
        local_client(app, path) as desktop,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as web,
    ):
        for query, location in [
            ("", "/"),
            ("?panel=tools", "/panels/tools"),
            (f"?panel=terminal&instance_id={ref}", f"/panels/terminal/{local.id}/native%3Fx%3D1"),
        ]:
            ticket = (await desktop.post("login" + query)).raise_for_status().json()["url"]
            opened = await web.get(ticket)
            assert opened.status_code == 303 and opened.headers["location"] == location
            page = await web.get(opened.next_request.url)
            policy = page.raise_for_status().headers["content-security-policy"]
            assert "script-src 'self';" in policy
            assert "ws://127.0.0.1:3355" in policy
            assert "frame-ancestors 'none'" in policy
            if query:
                assert "frame-src 'none'" in policy
            else:
                assert "frame-src 'self' http: https:" in policy
            assert (await web.get(ticket)).status_code == 403
        assert (await desktop.post("login?panel=https://example.org")).status_code == 422
        assert (await desktop.post("login?panel=terminal")).status_code == 404
        state.save_target(local.model_copy(update={"transport": "paired"}))
        assert (await desktop.post(f"login?panel=terminal&instance_id={ref}")).status_code == 403


@pytest.mark.asyncio
async def test_terminal_websocket_checks_owner_origin_and_session(tmp_path, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("HOME", str(tmp_path))
    fixture = FixtureTool()
    fixture.read = AsyncMock(return_value={"workspace": str(tmp_path)})
    monkeypatch.setitem(CONNECTORS, "fixture", fixture)
    state = State(tmp_path / "config", tmp_path / "state")
    local = state.add(target(provider="fixture", account="dev", hostname="localhost"))
    path = tmp_path / "jet.sock"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        app = application(state, None, sock.getsockname()[1], path)
        async with (
            serve(app, listener=sock) as url,
            local_client(app, path) as desktop,
            httpx.AsyncClient(trust_env=False) as browser,
        ):
            ws = url.replace("http:", "ws:") + f"/api/v1/targets/{local.id}/threads/native/terminal"
            login = (await desktop.post("login")).json()["url"]
            await browser.get(login)
            headers = {"Cookie": "; ".join(f"{k}={v}" for k, v in browser.cookies.items())}
            for origin, cookies in [(url, {}), (None, headers), ("https://example.org", headers)]:
                with pytest.raises(InvalidStatus):
                    async with connect(ws, proxy=None, origin=origin, additional_headers=cookies):
                        pytest.fail()
            fixture.read.assert_not_called()
            async with connect(ws, proxy=None, origin=url, additional_headers=headers) as channel:
                assert json.loads(await channel.recv()) == {"type": "ready"}
                await channel.send('{"type":"resize","cols":97,"rows":27}')
                await channel.send(b"pwd; stty size\n")
                assert str(tmp_path).encode() in await until(channel.recv, b"27 97")
                fixture.read.assert_awaited_once_with("localhost", "native")
                state.save_target(local.model_copy(update={"registration": "disabled"}))
                await channel.send(b"pwd\n")
                await channel.wait_closed()
            state.save_target(local.model_copy(update={"transport": "paired"}))
            with pytest.raises(InvalidStatus):
                async with connect(ws, proxy=None, origin=url, additional_headers=headers):
                    pytest.fail()
