from unittest.mock import AsyncMock

import httpx
import pytest
from test_sharing import local_client
from test_tools import MCP, target

from jet.server import application
from jet.state import State
from jet.tools import host


@pytest.mark.asyncio
async def test_lane_status_only_checks_enabled_assignments(tmp_path, monkeypatch):
    state = State(tmp_path / "config", tmp_path / "state")
    local = state.add(target())
    path = tmp_path / "jet.sock"
    request = AsyncMock(return_value={"claims": {}})
    monkeypatch.setattr(host, "request", request)
    async with local_client(application(state, None, 3456, path), path) as client:
        tools = [
            {
                "tool": {"kind": "lane", "name": "chrome_" + name},
                "enabled": active,
                "sessions": assigned,
            }
            for name, active, assigned in [
                ("03", True, [str(local.session_id)]),
                ("07", False, [str(local.session_id)]),
                ("vault", True, []),
            ]
        ]
        (await client.put("tools", json={"items": tools})).raise_for_status()
        request.assert_not_awaited()
        (await client.get(f"tools/{local.id}/lanes")).raise_for_status()
        request.assert_awaited_once_with(local, "lanes", assigned=["chrome_03"])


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
