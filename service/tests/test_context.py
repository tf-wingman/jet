import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from jet import ssh
from jet.connectors import connector
from jet.connectors.codex.adapter import follow_codex
from jet.connectors.codex.client import Codex
from jet.connectors.opencode.client import OpenCode


@pytest.mark.asyncio
async def test_read_last_context_on_host_without_resuming_or_returning_content(
    tmp_path, monkeypatch
):
    path = tmp_path / "rollout-date-test.jsonl"
    usage = {
        "last_token_usage": {"total_tokens": 8123},
        "total_token_usage": {"total_tokens": 96939},
        "model_context_window": 258400,
    }
    event = {"type": "event_msg", "payload": {"type": "token_count", "info": usage}}
    path.write_text("sensitive\n" + json.dumps(event) + '\n{"type":"token_count"')
    run = ssh.command

    async def host(alias, script):
        assert alias == "build"
        response = await run(None, script)
        assert json.loads(response) == [8123, 258400]
        return response

    monkeypatch.setattr(ssh, "command", host)
    remote = Codex(None, "build")
    remote.read_thread = AsyncMock(return_value={"path": str(path), "id": "test", "cwd": "/work"})
    tool = connector("codex")
    _, value = await tool.read_with_context(remote, "test")
    assert value == {"used": 8123, "limit": 258400}
    remote.alias = None
    assert (await tool.read_with_context(remote, "unrelated"))[1] is None
    link = tmp_path / "rollout-link-test.jsonl"
    link.symlink_to(path)
    remote.read_thread.return_value["path"] = str(link)
    assert (await tool.read_with_context(remote, "test"))[1] is None


@pytest.mark.asyncio
async def test_codex_live_usage_is_for_the_current_turn():
    remote = Codex(None)
    current = {"threadId": "thread", "turnId": "active"}
    tokens = {"last": {"totalTokens": 42}, "total": {"totalTokens": 200}}
    remote.notifications.put_nowait(
        {"method": "thread/tokenUsage/updated", "params": {**current, "tokenUsage": tokens}}
    )
    remote.notifications.put_nowait(
        {"method": "turn/completed", "params": {**current, "turn": {"status": "completed"}}}
    )
    turn = {"turn_id": "active"}
    await asyncio.wait_for(follow_codex(remote, "thread", turn), timeout=1)
    assert turn["context"] == {"used": 42, "limit": None}


@pytest.mark.asyncio
async def test_opencode_measured_usage_and_fallback_on_older_servers():
    def serve(request):
        if request.url.path.startswith("/api/session/"):
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": request.url.path.split("/")[-1],
                        "location": {"directory": "/work"},
                    }
                },
            )
        if "ses_older" in request.url.path:
            return httpx.Response(404)
        assert request.url.path == "/api/experimental/session/ses_test/context/usage"
        assert request.url.params["includeText"] == "false"
        return httpx.Response(200, json={"data": {"window": {"measured": 650, "limit": 8192}}})

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as client:
        remote = OpenCode(client, "2.6.7")
        tool = connector("opencode")
        assert (await tool.read_with_context(remote, "ses_test"))[1] == {"used": 650, "limit": 8192}
        assert (await tool.read_with_context(remote, "ses_older"))[1] is None
