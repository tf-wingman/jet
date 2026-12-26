import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from test_connectors import FixtureTool

from jet.connectors import CONNECTORS, connector
from jet.connectors.base import Disconnected
from jet.connectors.codex.adapter import follow_codex
from jet.connectors.codex.client import Codex
from jet.connectors.opencode.client import OpenCode
from jet.runtime import Runtime
from jet.state import Conflict, SshSettings, State, Target


@pytest.mark.asyncio
@pytest.mark.parametrize("form", [True, False])
async def test_codex_mcp_approvals_never_offer_persistent_grants(form):
    remote = Codex(None)
    remote.send = AsyncMock()
    turn = {"key": uuid4(), "turn_id": "turn", "decisions": {}}
    question = "mcp_tool_call_approval_1"
    if form:
        method = "mcpServer/elicitation/request"
        details = {
            "mode": "form",
            "serverName": "jet-docs",
            "message": "Allow read?",
            "_meta": {"codex_approval_kind": "mcp_tool_call", "persist": "always"},
        }
    else:
        method = "item/tool/requestUserInput"
        details = {
            "questions": [
                {
                    "id": question,
                    "question": "Allow read?",
                    "options": [{"label": "Allow"}, {"label": "Cancel"}],
                }
            ]
        }
    remote.notifications.put_nowait(
        {"method": method, "id": 7, "params": {"threadId": "t", "turnId": "turn", **details}}
    )
    remote.notifications.put_nowait(
        {
            "method": "turn/completed",
            "params": {"threadId": "t", "turn": {"id": "turn", "status": "completed"}},
        }
    )
    await follow_codex(remote, "t", turn)
    (decision,) = turn["decisions"].values()
    adapter = connector("codex")
    with pytest.raises(ValueError):
        await adapter.answer(remote, "t", "turn", decision, "always")
    await adapter.answer(remote, "t", "turn", decision, "accept")
    expected = (
        {"action": "accept", "content": {}}
        if form
        else {"answers": {question: {"answers": ["Allow"]}}}
    )
    remote.send.assert_awaited_once_with({"id": 7, "result": expected})


@pytest.mark.asyncio
async def test_only_definitively_rejected_commands_can_run_again(tmp_path, monkeypatch):
    tool = FixtureTool()
    tool.command = AsyncMock(side_effect=[{"message": "Accepted"}, Disconnected("Lost reply")])
    monkeypatch.setitem(CONNECTORS, tool.id, tool)
    state = State(tmp_path / "config", tmp_path / "state")
    runtime = Runtime(state)
    target = await runtime.register(SshSettings(label="Test", alias="host", provider=tool.id))
    compact, fork = uuid4(), uuid4()
    runtime.turns[target.id, "main"] = {"key": uuid4()}
    with pytest.raises(Conflict):
        await runtime.command(target, "main", compact, "compact")
    assert state.commands[str(compact)]["state"] == "rejected"
    runtime.turns.clear()
    result = await runtime.command(target, "main", compact, "compact")
    runtime.turns[target.id, "main"] = {"key": uuid4()}
    assert await runtime.command(target, "main", compact, "compact") == result
    for _ in range(2):
        with pytest.raises(Disconnected, match="did not confirm /fork"):
            await runtime.command(target, "main", fork, "fork")
    assert state.commands[str(fork)]["state"] == "uncertain"
    assert tool.command.await_count == 2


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
