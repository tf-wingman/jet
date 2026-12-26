import httpx
import pytest
from test_sharing import local_client
from test_tools import MCP, target

from jet.server import application
from jet.state import State


@pytest.mark.asyncio
async def test_library_requires_owner_and_rejects_stale_writers(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    local = state.add(target())
    path = tmp_path / "jet.sock"
    app = application(state, None, 3456, path)
    async with local_client(app, path) as desktop:
        initial = (await desktop.get("tools")).raise_for_status().json()
        assert initial == {"version": 1, "revision": 0, "items": []}
        draft = {**initial, "items": [{"tool": MCP, "sessions": [str(local.session_id)]}]}
        login = (await desktop.post("login")).json()["url"]
        origin = "http://127.0.0.1:3456"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=origin
        ) as web:
            assert (await web.get("/api/v1/tools")).status_code == 401
            assert (await web.get(login)).status_code == 303
            assert (await web.put("/api/v1/tools", json=draft)).status_code == 403
            web.headers["origin"] = origin
            saved = (await web.put("/api/v1/tools", json=draft)).raise_for_status()
            assert saved.headers["cache-control"] == "no-store"
            assert saved.json()["revision"] == 1
            assert (await desktop.get("tools")).json() == saved.json()
            assert (await desktop.put("tools", json=draft)).status_code == 409
            invalid = await web.put("/api/v1/tools", json={"items": [{"tool": "secret"}]})
            assert invalid.status_code == 422 and "secret" not in invalid.text
