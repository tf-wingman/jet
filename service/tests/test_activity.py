import asyncio
import json
import socket
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
import uvicorn

from jet import native
from jet.connectors import connector
from jet.connectors.codex.client import Codex
from jet.runtime import Runtime
from jet.server import JetServer, application, listen
from jet.state import Conflict, State, Target


def external_codex(status="active"):
    remote = Codex(None)
    remote.read_thread = AsyncMock(
        return_value={"id": "thread", "status": {"type": status}, "cwd": "/work"}
    )
    remote.list_turns = AsyncMock(
        return_value={
            "data": [
                {
                    "id": "external",
                    "status": "inProgress",
                    "startedAt": 1234,
                    "items": [{"type": "agentMessage", "text": "Working"}],
                }
            ]
        }
    )
    return remote


@pytest.mark.asyncio
async def test_codex_observes_only_the_latest_turn_without_resuming():
    tool = connector("codex")
    remote = external_codex()
    first = await tool.observe(remote, "thread")
    remote.list_turns.assert_awaited_once_with("thread", limit=1, view="summary")
    assert first.started_at_ms == 1234000
    assert not first.waiting_for_input
    assert await tool.observe(remote, "thread") == first
    latest = remote.list_turns.return_value["data"][0]
    latest["items"][0]["text"] += " more"
    assert (await tool.observe(remote, "thread")).revision != first.revision
    for flag in ("waitingOnApproval", "waitingOnUserInput"):
        remote.read_thread.return_value["status"]["activeFlags"] = [flag]
        assert (await tool.observe(remote, "thread")).waiting_for_input
    latest["status"] = "completed"
    assert (await tool.observe(remote, "thread")).started_at_ms is None
    remote.list_turns.return_value["data"] = []
    assert await tool.observe(remote, "thread")
    remote.read_thread.return_value["status"]["type"] = "idle"
    assert await tool.observe(remote, "thread") is None


@pytest.mark.asyncio
async def test_codex_refreshes_when_progress_is_absent_from_the_turn_summary():
    tool = connector("codex")
    remote = external_codex()
    thread = remote.read_thread.return_value
    thread["updatedAt"] = 1250
    first = await tool.observe(remote, "thread")
    thread["updatedAt"] += 1
    current = await tool.observe(remote, "thread")
    assert current.revision != first.revision
    assert current.started_at_ms == first.started_at_ms
    assert await tool.observe(remote, "thread") == current
    remote.list_turns.assert_awaited_with("thread", limit=1, view="summary")


@pytest.mark.asyncio
async def test_codex_detects_an_external_cli_but_not_a_crash_or_abort():
    tool = connector("codex")
    remote = external_codex("notLoaded")
    remote.writing_rollout = AsyncMock(return_value=False)
    assert await tool.observe(remote, "thread")
    latest = remote.list_turns.return_value["data"][0]
    latest["status"] = "interrupted"
    assert await tool.observe(remote, "thread") is None
    remote.writing_rollout.return_value = True
    assert (await tool.observe(remote, "thread")).started_at_ms == 1234000
    with pytest.raises(Conflict):
        await tool.manage(remote, "thread", {"archived": True})
    with pytest.raises(Conflict):
        await tool.run(remote, "thread", {"key": "example"}, None, None, None, None)
    remote.writing_rollout.reset_mock()
    latest["completedAt"] = 1235
    assert await tool.observe(remote, "thread") is None
    latest.update(status="completed", completedAt=None)
    assert await tool.observe(remote, "thread") is None
    remote.writing_rollout.assert_not_called()


@pytest.mark.asyncio
async def test_rollout_check_stays_on_the_selected_host(monkeypatch):
    command = AsyncMock(return_value="p7\nf10\naw\nn/tmp/a b/rollout-date-id.jsonl\n")
    monkeypatch.setattr("jet.ssh.command", command)
    remote = Codex(None, "build")
    thread = {"id": "id", "path": "/tmp/a b/rollout-date-other.jsonl"}
    assert not await remote.writing_rollout(thread)
    command.assert_not_awaited()
    thread["path"] = "/tmp/a b/rollout-date-id.jsonl"
    assert await remote.writing_rollout(thread)
    alias, probe = command.await_args.args
    assert alias == "build" and "'/tmp/a b/rollout-date-id.jsonl'" in probe
    command.return_value = "p7\nf10\nar\nn/tmp/a b/rollout-date-id.jsonl\n"
    assert not await remote.writing_rollout(thread)


@pytest.mark.asyncio
async def test_codex_lists_live_external_threads_without_opening_or_resuming_them(monkeypatch):
    remote = external_codex("notLoaded")
    rows = [
        {
            "id": name,
            "cwd": "/work",
            "path": f"/work/rollout-date-{name}.jsonl",
            "status": {"type": "notLoaded"},
        }
        for name in ("busy", "idle", "crashed")
    ]
    remote.call = AsyncMock(return_value={"data": rows, "nextCursor": "next"})
    probe = AsyncMock(
        return_value="p37\nf4\nau\nn/work/rollout-date-busy.jsonl\nf5\nar\nn/work/rollout-date-idle.jsonl\n"
    )
    monkeypatch.setattr("jet.ssh.command", probe)
    latest = remote.list_turns.return_value["data"][0]
    latest["status"] = "interrupted"
    items, cursor = await connector("codex").directory(remote, None, False)
    assert cursor == "next"
    assert [row["activity"] for row in items] == ["active", "notLoaded", "notLoaded"]
    assert "exec" in remote.call.await_args.args[1]["sourceKinds"]
    assert remote.call.await_args.args[1]["sortKey"] == "updated_at"
    probe.assert_awaited_once()
    remote.list_turns.assert_awaited_once_with("busy", limit=1, view="summary")
    remote.read_thread.assert_not_awaited()
    latest.update(status="completed", completedAt=1235)
    items, _ = await connector("codex").directory(remote, None, False)
    assert items[0]["activity"] != "active"
    probe.side_effect = OSError()
    items, _ = await connector("codex").directory(remote, None, False)
    assert len(items) == 3


@pytest.mark.asyncio
async def test_observation_is_shared_read_only_and_refreshes_through_completion(
    tmp_path, monkeypatch
):
    state = State(tmp_path / "config", tmp_path / "state")
    target = state.add(
        Target(
            id=uuid4(),
            account="dev",
            hostname="host",
            alias="host",
            label="Test",
            provider="codex",
            version="1",
        )
    )
    thread = {
        "id": "thread",
        "title": "Example",
        "archived": False,
        "target": str(target.id),
        "workspace": "/work",
        "activity": "active",
    }
    instance = next(iter(state.remember_threads([thread])))
    assert native.native_instance(instance, target, thread)["status"] == "running"
    remote = external_codex()
    opened = 0
    now = 0

    @asynccontextmanager
    async def connect(self, source):
        nonlocal opened
        assert source == target
        opened += 1
        yield remote

    monkeypatch.setattr(Runtime, "remote", connect)
    monkeypatch.setattr("jet.runtime.monotonic", lambda: now)
    socket = tmp_path / "test.sock"
    app = application(state, None, 58426, socket)

    async def on_socket(scope, receive, send):
        await app({**scope, "server": (str(socket), None)}, receive, send)

    web = f"/api/v1/targets/{target.id}/threads/thread/activity"
    coding = f"/native/v1/instances/{instance}/coding"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=on_socket), base_url="http://localhost"
        ) as client,
    ):
        browser, desktop = await asyncio.gather(client.get(web), client.get(coding))
        activity, snapshot = browser.json(), desktop.json()
        assert opened == remote.read_thread.await_count == 1
        assert activity["state"] == "running"
        assert activity["observed_revision"] == snapshot["observed_revision"]
        assert activity["started_at_ms"] == snapshot["started_at_ms"] == 1234000
        assert activity["actions"] == snapshot["actions"] == ["send"]
        assert snapshot["turn"] is None and not state.commands

        now += 2
        remote.read_thread.return_value["status"]["activeFlags"] = ["waitingOnApproval"]
        assert (await client.get(web)).json()["waiting_for_input"]
        assert (await client.get(coding)).json()["waiting_for_input"]
        now += 2
        remote.read_thread.return_value["status"]["type"] = "idle"
        assert (await client.get(web)).json()["state"] == "idle"
        assert (await client.get(coding)).json()["actions"] == ["send"]
        assert opened == 1


@pytest.fixture
def event_thread(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    target = state.add(
        Target(
            id=uuid4(),
            account="dev",
            hostname="host",
            alias="host",
            label="Test",
            provider="codex",
            version="1",
        )
    )
    instance = next(
        iter(
            state.remember_threads([{"id": "thread", "archived": False, "target": str(target.id)}])
        )
    )
    return state, target, instance


@pytest.mark.asyncio
async def test_event_stream_tracks_external_work_and_recovers_from_disconnect(event_thread):
    state, target, instance = event_thread
    runtime = Runtime(state)
    remote = external_codex()
    turn = await target.connector.observe(remote, "thread")
    runtime.observed_turn = AsyncMock(side_effect=[turn, None, OSError()])
    events = next(
        route.endpoint for route in native.router(runtime).routes if route.name == "events"
    )
    stream = (await events(instance)).body_iterator
    first = json.loads((await anext(stream)).split("data: ")[1])
    assert first["observed_revision"] == turn.revision
    assert '"observed_revision"' not in await anext(stream)
    assert "event: unavailable" in await anext(stream)
    await stream.aclose()


@pytest.mark.asyncio
async def test_shutdown_finishes_with_an_open_native_event_stream(
    event_thread, tmp_path, monkeypatch
):
    state, _, instance = event_thread
    monkeypatch.setattr(Runtime, "observed_turn", AsyncMock(return_value=None))
    path = tmp_path / "jet.sock"
    app = application(state, None, 58426, path)
    server = JetServer(
        uvicorn.Config(app, log_level="error", access_log=False, proxy_headers=False)
    )
    with listen(path, socket.socket(socket.AF_UNIX), str(path)) as listener:
        async with (
            asyncio.timeout(5),
            asyncio.TaskGroup() as tasks,
            httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(uds=str(path)), base_url="http://localhost"
            ) as client,
        ):
            serving = tasks.create_task(server.serve(sockets=[listener]))
            async with client.stream("GET", f"/native/v1/instances/{instance}/events") as response:
                lines = response.aiter_lines()
                assert await anext(lines) == "event: snapshot"
                server.should_exit = True
                await serving
                assert [line async for line in lines][-1] == ""
