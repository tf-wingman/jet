import asyncio
import hashlib
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from jet.attachments import Attachment
from jet.connectors.codex.client import Codex, CodexDisconnected, CodexError
from jet.connectors.opencode.adapter import open_turn_result
from jet.runtime import Runtime
from jet.server import application
from jet.state import State, Target


@pytest.fixture
def session(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    target = state.add(
        Target(
            id=uuid4(),
            account="dev",
            hostname="host",
            transport="local",
            label="Test",
            provider="codex",
            version="1",
        )
    )
    remote = Codex(None)
    remote.read_thread = AsyncMock(return_value={"id": "thread", "cwd": "/work"})
    remote.resume = AsyncMock()
    remote.start = AsyncMock(return_value={"turn": {"id": "main"}})
    remote.call = AsyncMock(return_value={"turnId": "main"})
    remote.list_turns = AsyncMock(return_value={"data": []})
    return state, target, remote


def notify(remote, method, **params):
    remote.notifications.put_nowait(
        {
            "method": method,
            "params": {"threadId": "thread", "turnId": "main", **params},
        }
    )


@pytest.mark.asyncio
async def test_web_and_native_send_share_one_turn_and_wait_for_provider_delivery(
    session, tmp_path, monkeypatch
):
    state, target, remote = session
    instance = next(
        iter(
            state.remember_threads([{"id": "thread", "archived": False, "target": str(target.id)}])
        )
    )

    @asynccontextmanager
    async def connect(self, source):
        assert source == target
        yield remote

    monkeypatch.setattr(Runtime, "remote", connect)
    socket = tmp_path / "test.sock"
    app = application(state, None, 58426, socket)

    async def on_socket(scope, receive, send):
        await app({**scope, "server": (str(socket), None)}, receive, send)

    web = f"/api/v1/targets/{target.id}/threads/thread"
    native = f"/native/v1/instances/{instance}"
    first, second, third = map(str, (uuid4(), uuid4(), uuid4()))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=on_socket), base_url="http://localhost"
        ) as client,
    ):
        initial = await client.post(web + "/turns", json={"key": first, "text": "start"})
        assert initial.json()["turn_id"] == "main"
        start = (await client.get(web + "/activity")).json()["started_at_ms"]
        notify(remote, "item/agentMessage/delta", delta="Before")
        notify(remote, "item/started", item={"type": "commandExecution"})
        for _ in range(2):
            response = await client.post(
                native + "/turns", json={"text": "follow"}, headers={"Idempotency-Key": second}
            )
            assert response.json()["request_id"] == second
        remote.call.assert_awaited_once_with(
            "turn/steer",
            {
                "threadId": "thread",
                "expectedTurnId": "main",
                "clientUserMessageId": second,
                "input": [{"type": "text", "text": "follow", "text_elements": []}],
            },
        )
        snapshot = (await client.get(native + "/coding")).json()
        assert snapshot["actions"] == ["send"]
        assert snapshot["started_at_ms"] == start
        assert snapshot["turn"]["request_id"] == first
        assert snapshot["queued_message"] == "follow"
        assert snapshot["text"] == "Before"
        notify(remote, "item/started", item={"type": "userMessage", "clientId": second})
        notify(remote, "item/agentMessage/delta", delta="After")
        activity = (await client.get(web + "/activity")).json()
        assert activity["reply"] == "After"
        assert activity["input_revision"] == second
        assert not activity["queued_message"]
        body = {"key": third, "text": "another"}
        for _ in range(2):
            assert (await client.post(web + "/turns", json=body)).json()["state"] == "running"
        assert remote.call.await_count == 2
        assert remote.start.await_count == 1
        notify(remote, "turn/completed", turn={"id": "main", "status": "completed"})
        await asyncio.sleep(0)
        assert [state.commands[key]["state"] for key in (first, second, third)] == ["completed"] * 3


@pytest.mark.asyncio
async def test_steer_files_survive_until_completion_and_lost_ack_never_replays(session):
    state, target, remote = session
    runtime = Runtime(state)

    @asynccontextmanager
    async def connect(source):
        yield remote

    runtime.remote = connect
    content = b"test"
    file = Attachment(filename="example.txt", hash=hashlib.sha256(content).hexdigest())

    async def stream():
        yield content

    await runtime.files.put(target, "thread", file.hash, stream())
    key, unknown = uuid4(), uuid4()
    await runtime.send(target, "thread", uuid4(), "start", None, None)
    try:
        await runtime.send(target, "thread", key, "", None, None, [file])
        path = runtime.files.root / state.commands[str(key)]["attachment_directory"]
        assert next(path.iterdir()).read_bytes() == content
        assert "example.txt" in remote.call.await_args.args[1]["input"][0]["text"]
        remote.call.side_effect = CodexDisconnected("lost")
        for _ in range(2):
            result = await runtime.send(target, "thread", unknown, "lost", None, None)
            assert result["state"] == "uncertain"
        assert remote.call.await_count == 2
        assert remote.start.await_count == 1
    finally:
        notify(remote, "turn/completed", turn={"id": "main", "status": "completed"})
        await asyncio.gather(*runtime.jobs)
    assert not path.exists()
    assert state.commands[str(unknown)]["state"] == "uncertain"


@pytest.mark.asyncio
async def test_shared_daemon_accepts_input_without_resuming_the_other_client(session):
    _, target, remote = session
    key = uuid4()
    message = {"type": "userMessage", "clientId": str(key)}
    remote.read_thread.return_value["status"] = {"type": "active"}
    remote.list_turns.side_effect = [
        {"data": [{"status": "inProgress", "id": "main", "startedAt": 123}]},
        {"data": [{"status": "completed", "id": "main", "items": [message]}]},
        {"data": [{"status": "completed", "id": "main"}]},
    ]
    turn = {"key": key, "text": "follow", "started_at_ms": 999, "waiting": {}}
    states = []

    def record(status, **values):
        states.append(status)
        if status == "running":
            assert turn["waiting"] == {key: "follow"}
        turn.update(values)

    await target.connector.run(
        remote, "thread", turn, None, None, AsyncMock(return_value=[]), record
    )
    assert states == ["running", "completed"]
    assert turn["started_at_ms"] == 123000
    assert not turn["waiting"]
    assert turn["input_revision"] == str(key)
    assert remote.call.await_args.args[0] == "turn/steer"
    remote.resume.assert_not_awaited()
    remote.start.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_an_explicitly_finished_codex_turn_allows_a_new_start(session):
    _, target, remote = session
    send = target.connector.steer
    remote.call.side_effect = CodexError({"message": "no active turn to steer"})
    assert await send(remote, "thread", {"turn_id": "main"}, uuid4(), "follow", []) is None
    remote.call.side_effect = CodexError({"message": "cannot steer a review turn"})
    with pytest.raises(CodexError):
        await send(remote, "thread", {"turn_id": "main"}, uuid4(), "follow", [])


@pytest.mark.asyncio
async def test_send_during_startup_survives_a_turn_ending_before_steer(session):
    state, target, first = session
    runtime = Runtime(state)
    second = Codex(None)
    second.read_thread = first.read_thread
    second.resume = AsyncMock()
    second.start = AsyncMock(return_value={"turn": {"id": "next"}})
    second.list_turns = AsyncMock(return_value={"data": []})
    connections = iter([first, second])

    @asynccontextmanager
    async def connect(source):
        yield next(connections)

    runtime.remote = connect
    first.call.side_effect = CodexError({"message": "no active turn to steer"})
    key = uuid4()
    initial, follow, retry = await asyncio.gather(
        runtime.send(target, "thread", uuid4(), "one", None, None),
        runtime.send(target, "thread", key, "two", None, None),
        runtime.send(target, "thread", key, "two", None, None),
    )
    try:
        assert initial["turn_id"] == "main"
        assert follow == retry == {"state": "running", "turn_id": "next"}
        first.call.assert_awaited_once()
        second.start.assert_awaited_once()
        assert second.start.await_args.args == ("thread", "two", str(key))
        # A late event from the old connection must not remove the replacement.
        notify(first, "turn/completed", turn={"id": "main", "status": "completed"})
        await asyncio.sleep(0)
        assert runtime.active_turn(target, "thread")["key"] == key
    finally:
        notify(second, "turn/completed", turnId="next", turn={"id": "next", "status": "completed"})
        await asyncio.wait_for(asyncio.gather(*runtime.jobs), 2)
    assert state.commands[str(key)]["state"] == "completed"


def test_opencode_one_idle_marker_completes_multiple_inputs_in_the_same_execution():
    messages = [
        {"type": "idle", "id": "new", "outcome": "failed"},
        {"type": "user", "id": "unrelated"},
        {"type": "idle", "id": "end", "outcome": "succeeded"},
        {"type": "assistant", "id": "answer"},
        {"type": "user", "id": "follow"},
        {"type": "assistant", "id": "tool"},
        {"type": "user", "id": "first"},
    ]
    for message in ("first", "follow"):
        assert open_turn_result(messages, message) == (
            "completed",
            {"turn_id": message, "output_entry_id": "answer"},
        )
