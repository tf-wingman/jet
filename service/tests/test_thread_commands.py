import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from jet.connectors import connector
from jet.connectors.codex.client import Codex
from jet.connectors.opencode.client import OpenCode
from jet.runtime import Runtime
from jet.state import Conflict, State, Target


@pytest.mark.asyncio
async def test_opencode_side_question_fork_and_compaction_use_native_operations():
    commands = []

    def serve(request):
        path = request.url.path
        if path == "/api/session/active":
            return httpx.Response(200, json={"data": {}})
        commands.append((path, json.loads(request.content)))
        return httpx.Response(
            200,
            json={
                "data": {"id": "ses_child", "text": "Answer", "location": {"directory": "/work"}}
            },
        )

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as http:
        remote = OpenCode(http, "2.6.7")
        adapter = connector("opencode")
        key = uuid4()
        assert await adapter.command(remote, "ses_1", "btw", "Why?", key) == {"answer": "Answer"}
        fork = await adapter.command(remote, "ses_1", "fork", "", uuid4())
        assert fork["thread"]["id"] == "ses_child"
        await adapter.command(remote, "ses_1", "compact", "", key)
        assert [a for a, _ in commands] == [
            "/api/session/ses_1/generate",
            "/api/session/ses_1/fork",
            "/api/session/ses_1/compact",
        ]
        assert commands[0][1]["prompt"].endswith("Why?")
        assert commands[1][1] == {}
        assert commands[2][1]["id"] == "msg_" + key.hex


@pytest.mark.asyncio
async def test_codex_side_question_leaves_running_turn_untouched(tmp_path, monkeypatch):
    state = State(tmp_path / "config", tmp_path / "data")
    runtime = Runtime(state)
    target = state.add(
        Target(
            label="Dev",
            provider="codex",
            transport="local",
            id=uuid4(),
            account="user",
            hostname="machine",
            version="1",
        )
    )
    remote = Codex(None)

    @asynccontextmanager
    async def connect(_):
        yield remote

    monkeypatch.setattr(runtime, "remote", connect)
    remote.call = AsyncMock(
        return_value={"thread": {"id": "child", "ephemeral": True, "cwd": "/work"}}
    )
    remote.start = AsyncMock(return_value={"turn": {"id": "side-turn"}})
    for child, turn, delta in [("main", "original", "Private"), ("child", "side-turn", "Answer")]:
        remote.notifications.put_nowait(
            {
                "method": "item/agentMessage/delta",
                "params": {"threadId": child, "turnId": turn, "delta": delta},
            }
        )
    remote.notifications.put_nowait(
        {
            "method": "turn/completed",
            "params": {"threadId": "child", "turn": {"id": "side-turn", "status": "completed"}},
        }
    )
    parent = runtime.turns[target.id, "main"] = {"key": uuid4()}
    answer = await runtime.command(target, "main", uuid4(), "btw", "Why?")
    assert answer == {"answer": "Answer"}
    assert not state.commands and not state.threads
    assert runtime.turns[target.id, "main"] is parent
    method, options = remote.call.await_args.args
    assert method == "thread/fork" and options["threadId"] == "main"
    assert options["ephemeral"] and options["sandbox"] == "read-only"
    assert remote.start.await_args.args[:2] == ("child", "Why?")
    with pytest.raises(Conflict):
        await runtime.command(target, "main", uuid4(), "compact")
    with pytest.raises(ValueError):
        await runtime.command(target, "main", uuid4(), "btw", " ")
    key = uuid4()
    state.change_settings(target.id, "main", {"model": "chosen"})
    remote.call.reset_mock()
    remote.call.return_value["thread"].update(ephemeral=False, name="Keyboard")
    remote.rename = AsyncMock()
    for _ in range(2):
        result = await runtime.command(target, "main", key, "fork")
        assert result["thread"]["id"] == "child"
        assert result["thread"]["title"] == "Fork · Keyboard"
        assert result["thread"]["model"] == "chosen"
    remote.rename.assert_awaited_once_with("child", "Fork · Keyboard")
    assert remote.call.await_count == 1
    assert not remote.call.await_args.args[1]["ephemeral"]


@pytest.mark.asyncio
async def test_compact_resumes_then_compacts_only_the_selected_codex_thread():
    remote = Codex(None)
    remote.read_thread = AsyncMock(
        return_value={"id": "parent", "cwd": "/work", "status": {"type": "idle"}}
    )
    remote.resume = AsyncMock()
    remote.call = AsyncMock()
    await connector("codex").command(remote, "parent", "compact", "", uuid4())
    remote.resume.assert_awaited_once_with("parent", "/work")
    remote.call.assert_awaited_once_with("thread/compact/start", {"threadId": "parent"})
