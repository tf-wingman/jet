import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from jet import native
from jet.connectors import CONNECTORS
from jet.connectors.base import Connector, summary
from jet.runtime import Runtime
from jet.server import application
from jet.state import SshSettings, State


class FixtureTool(Connector):
    id = "fixture"
    name = "Fixture tool"

    async def identity(self, settings):
        return "dev", settings.alias

    async def start(self, settings):
        pass

    @asynccontextmanager
    async def connect(self, settings):
        yield settings.alias

    async def probe(self, remote):
        return "1"

    async def workspace(self, settings, path):
        return path

    async def models(self, remote, settings, workspace):
        return [{"id": remote, "label": "Test model", "efforts": []}]

    async def create(self, remote, workspace, title, key, model):
        return summary("local", title, workspace, 0)

    async def directory(self, remote, cursor, archived):
        return [await self.read(remote, "local")], None

    async def read(self, remote, thread):
        return summary(thread, "Example", "/work", 0)

    async def history(self, remote, thread, cursor, attach_work):
        return [{"id": "1", "role": "assistant", "text": remote}], None

    async def manage(self, remote, thread, changes):
        return await self.read(remote, thread)

    async def stage(self, files, target, inputs):
        assert not inputs
        return []

    async def release(self, files, target, path):
        raise AssertionError("There were no staged attachments")

    async def run(self, remote, thread, turn, model, effort, stage, record):
        await stage()
        record("running", turn_id="fixture-turn")

    async def find_turn(self, remote, thread, key):
        return "completed", {"output_entry_id": "1"}

    async def answer(self, remote, thread, turn_id, decision, choice):
        return False


@pytest.mark.asyncio
async def test_registered_tool_routes_without_a_builtin_protocol(tmp_path, monkeypatch):
    monkeypatch.setitem(CONNECTORS, FixtureTool.id, FixtureTool())
    state = State(tmp_path / "config", tmp_path / "state")
    runtime = Runtime(state)
    settings = SshSettings(label="Test", alias="host", provider="fixture")
    target = state.add(await runtime.probe(settings))
    assert target.public()["connector"]["name"] == "Fixture tool"
    assert (await runtime.models(target))[0]["id"] == "host"
    created = await runtime.create(target, uuid4(), "/work", "Example")
    assert created["thread"] == (await runtime.directory(target))["items"][0]
    assert (await runtime.history(target, "local"))["items"][0]["text"] == "host"
    key = uuid4()
    await runtime.send(target, "local", key, "hi", None, None)
    await asyncio.gather(*runtime.jobs)
    reopened = Runtime(State(tmp_path / "config", tmp_path / "state"))
    result = await reopened.send(target, "local", key, "hi", None, None)
    assert result["state"] == "completed"
    assert not reopened.jobs
    await reopened.manage(target, "local", {"archived": True}, 0)
    assert not (await reopened.directory(target))["items"]
    assert (await reopened.directory(target, archived=True))["items"][0]["archived"]


def test_only_installed_tools_are_advertised_and_allowed(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    socket = tmp_path / "jet.sock"
    app = application(state, None, 58426, socket)
    with TestClient(app, base_url="http://127.0.0.1:58426") as client:
        assert client.get("/api/v1/connectors").status_code == 401
    with pytest.raises(ValueError, match="installed coding tool"):
        SshSettings(label="Other", alias="host", provider="other")
    assert set(CONNECTORS) == {"codex", "opencode"}
    assert CONNECTORS["codex"].actions == ("interrupt", "steer")
    assert not CONNECTORS["opencode"].actions
    assert CONNECTORS["opencode"].password_required


@pytest.mark.asyncio
async def test_offline_directory_does_not_revive_deleted_threads(tmp_path, monkeypatch):
    monkeypatch.setitem(CONNECTORS, FixtureTool.id, FixtureTool())
    state = State(tmp_path / "config", tmp_path / "state")
    runtime = Runtime(state)
    state.add(await runtime.probe(SshSettings(label="Test", alias="host", provider="fixture")))
    threads = ["old"]

    async def directory(self, remote, cursor, archived):
        if threads is None or cursor:
            raise OSError("unavailable")
        return [summary(key, key, "/work", 0) for key in threads], "later" if threads else None

    monkeypatch.setattr(FixtureTool, "directory", directory)

    def reader(runtime):
        return next(
            route.endpoint for route in native.router(runtime).routes if route.name == "instances"
        )

    read = reader(runtime)
    old = (await read())["items"][0]
    threads = ["new"]
    page = await read()
    assert [item["label"] for item in page["items"]] == ["new"]
    assert old["id"] in state.threads
    later = await read(cursor=page["next_cursor"])
    assert later["hosts"][0]["offline"] and not later["items"]
    threads = None
    read = reader(Runtime(State(tmp_path / "config", tmp_path / "state")))
    offline = await read()
    assert [item["label"] for item in offline["items"]] == ["new"]
    assert offline["items"][0]["reachability"] == "offline"
    assert not (await read(lifecycle="ended"))["items"]
    threads = []
    assert not (await read())["items"]
    threads = None
    assert not (await read())["items"]


@pytest.mark.asyncio
async def test_native_clients_create_threads_from_the_shared_target_catalog(tmp_path, monkeypatch):
    monkeypatch.setitem(CONNECTORS, FixtureTool.id, FixtureTool())
    state = State(tmp_path / "config", tmp_path / "state")
    socket = tmp_path / "jet.sock"
    app = application(state, None, 58426, socket)

    async def on_socket(scope, receive, send):
        await app({**scope, "server": (str(socket), None)}, receive, send)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=on_socket), base_url="http://localhost"
    ) as client:
        meta = (await client.get("/native/v1/meta")).raise_for_status().json()
        catalog = (await client.get("/api/v1/connectors")).raise_for_status().json()
        assert meta["connectors"] == catalog["items"]
        tool = next(item for item in meta["connectors"] if item["id"] == "fixture")
        response = await client.post(
            "/api/v1/targets",
            json={"label": "Test", "alias": "host", "provider": tool["id"]},
        )
        assert response.status_code == 201
        targets = (await client.get("/api/v1/targets")).raise_for_status().json()
        target = targets["items"][0]
        assert target["connector"] == tool
        assert target["direct"] is True

        async def empty(self, remote, cursor, archived):
            return [], None

        async def offline(self, remote, cursor, archived):
            raise OSError("unavailable")

        with monkeypatch.context() as patch:
            for directory, unavailable in [(empty, False), (offline, True)]:
                patch.setattr(FixtureTool, "directory", directory)
                result = (await client.get("/native/v1/instances")).raise_for_status().json()
                assert result["items"] == []
                assert result["hosts"] == [
                    {
                        "id": target["id"],
                        "label": "Test",
                        "address": "dev@host",
                        "transport": "ssh",
                        "direct": True,
                        "tool": tool["name"],
                        "offline": unavailable,
                    }
                ]

        models = await client.get(f"/api/v1/targets/{target['id']}/models")
        model = models.raise_for_status().json()["items"][0]
        assert model["label"] == "Test model"
        draft = {
            "target_id": target["id"],
            "label": "Example",
            "workspace": "/work",
            "model": model["id"],
            "effort": "default",
        }
        headers = {"Idempotency-Key": str(uuid4())}
        created = await client.post("/native/v1/instances", json=draft, headers=headers)
        thread = created.raise_for_status().json()
        assert thread["target"] == {"id": target["id"], "label": target["label"]}
        assert thread["tool_name"] == tool["name"]
        assert thread["model"] == model["id"]

        async def mock_preview(alias, workspace, path):
            assert (alias, workspace, path) == ("host", "/work", "app.rs")
            return {"path": path}

        monkeypatch.setattr("jet.preview.preview", mock_preview)
        for prefix in (
            f"/native/v1/instances/{thread['id']}",
            f"/api/v1/targets/{target['id']}/threads/local",
        ):
            view = await client.get(f"{prefix}/preview", params={"path": "app.rs"})
            assert view.raise_for_status().json() == {"path": "app.rs"}

        restored = await client.get(f"/native/v1/instances/{thread['id']}")
        assert restored.raise_for_status().json()["model"] == model["id"]
        repeated = await client.post("/native/v1/instances", json=draft, headers=headers)
        assert repeated.raise_for_status().json() == thread
        # Both APIs must report the original start time even on re-opening a thread.
        finish = asyncio.Event()

        async def hold(self, remote, thread, turn, model, effort, stage, record):
            record("running", turn_id="test")
            await finish.wait()
            record("completed")

        monkeypatch.setattr(FixtureTool, "run", hold)
        instance = f"/native/v1/instances/{thread['id']}"
        activity = f"/api/v1/targets/{target['id']}/threads/local/activity"
        try:
            await client.post(
                f"{instance}/turns", json={"text": "hello"},
                headers={"Idempotency-Key": str(uuid4())},
            )
            snapshot = (await client.get(f"{instance}/coding")).raise_for_status().json()
            start = snapshot["started_at_ms"]
            assert start > 0
            for _ in range(2):
                assert (await client.get(activity)).json()["started_at_ms"] == start
        finally:
            finish.set()
            await asyncio.sleep(0)
        assert (await client.get(f"{instance}/coding")).json()["started_at_ms"] is None
        assert (await client.get(activity)).json()["state"] == "idle"
        missing = await client.post(
            "/native/v1/instances", json={**draft, "target_id": str(uuid4())}, headers=headers
        )
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_runtime_routes_controls_from_the_recorded_tool_turn(tmp_path, monkeypatch):
    started = asyncio.Event()
    finish = asyncio.Event()
    deliveries = []

    class ControllableTool(FixtureTool):
        actions = ("interrupt",)

        async def run(self, remote, thread, turn, model, effort, stage, record):
            record("running", turn_id="owned")
            started.set()
            await finish.wait()
            record("interrupted")

        async def control(self, remote, thread, turn_id, key, action, text):
            deliveries.append((remote, thread, turn_id, action))
            finish.set()

    monkeypatch.setitem(CONNECTORS, FixtureTool.id, ControllableTool())
    state = State(tmp_path / "config", tmp_path / "state")
    runtime = Runtime(state)
    settings = SshSettings(label="Test", alias="host", provider="fixture")
    target = state.add(await runtime.probe(settings))
    key = uuid4()
    await runtime.send(target, "local", key, "hello", None, None)
    try:
        await asyncio.wait_for(started.wait(), 2)
        duplicate = await runtime.send(target, "local", key, "hello", None, None)
        assert duplicate == {"state": "running", "turn_id": "owned"}
        stale = await runtime.control(target, "local", "old", uuid4(), "interrupt")
        assert stale["state"] == "target_finished"
        unsupported = await runtime.control(target, "local", "owned", uuid4(), "steer")
        assert unsupported["state"] == "unsupported"
        result = await runtime.control(target, "local", "owned", uuid4(), "interrupt")
        assert result["state"] == "delivered"
        assert deliveries == [("host", "local", "owned", "interrupt")]
    finally:
        finish.set()
        await asyncio.gather(*runtime.jobs)
    assert state.commands[str(key)]["state"] == "interrupted"
    assert state.commands[str(key)]["turn_id"] == "owned"
    assert runtime.active_turn(target, "local") is None
