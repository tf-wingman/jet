from unittest.mock import AsyncMock

import pytest

from jet.connectors import connector
from jet.connectors.codex.client import Codex
from jet.state import Conflict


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
    command = AsyncMock(return_value="open\n")
    monkeypatch.setattr("jet.ssh.command", command)
    remote = Codex(None, "build")
    thread = {"id": "id", "path": "/tmp/a b/rollout-date-other.jsonl"}
    assert not await remote.writing_rollout(thread)
    command.assert_not_awaited()
    thread["path"] = "/tmp/a b/rollout-date-id.jsonl"
    assert await remote.writing_rollout(thread)
    alias, probe = command.await_args.args
    assert alias == "build" and "'/tmp/a b/rollout-date-id.jsonl'" in probe
    command.return_value = "closed\n"
    assert not await remote.writing_rollout(thread)
