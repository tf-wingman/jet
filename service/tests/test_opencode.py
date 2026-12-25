import json
from uuid import UUID

import httpx
import pytest

from jet.connectors.opencode.adapter import OpenCodeConnector
from jet.connectors.opencode.client import OpenCode, OpenCodeError


@pytest.mark.asyncio
async def test_model_selection_uses_the_opencode_catalog_id_for_creation_and_prompts():
    def serve(request):
        if request.url.path == "/api/model":
            model = {"id": "alias", "modelID": "upstream", "providerID": "test", "name": "Test"}
            return httpx.Response(200, json={"data": [{**model, "enabled": True}]})
        body = json.loads(request.content)
        assert body["model"] == {"providerID": "test", "id": "alias"}
        return httpx.Response(200, json={"data": body})

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as client:
        remote = OpenCode(client, "2.6.4")
        tool = OpenCodeConnector()
        model = (await tool.models(remote, None, None))[0]["id"]
        session = await tool.create(remote, "/work", "Test", UUID(int=1), model)
        await remote.switch_model(session["id"], model)


@pytest.mark.asyncio
async def test_open_code_send_reuses_provider_id_without_resubmitting_a_second_prompt():
    key = UUID("0a3fd628-dd54-49ea-ba38-18e48b7d8dee")
    message_id = "msg_" + key.hex
    bodies = []

    def serve(request):
        assert request.url.path == "/api/session/ses_example/prompt"
        bodies.append(request.content)
        return httpx.Response(200, json={"data": {"id": message_id}})

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as client:
        remote = OpenCode(client, "2.5.0")
        assert await remote.prompt("ses_example", "Hello", key) == {"id": message_id}
        await remote.prompt("ses_example", "Hello", key)
    assert bodies[0] == bodies[1]
    assert json.loads(bodies[0])["delivery"] == "steer"


@pytest.mark.asyncio
async def test_open_code_refuses_creation_receipt_from_another_workspace():
    key = UUID("0a3fd628-dd54-49ea-ba38-18e48b7d8dee")

    def serve(_):
        return httpx.Response(
            200, json={"data": {"id": "ses_" + key.hex, "location": {"directory": "/other"}}}
        )

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as client:
        with pytest.raises(OpenCodeError, match="different session or workspace"):
            await OpenCode(client, "2.5.0").create("/expected", "Hello", key)


@pytest.mark.asyncio
async def test_open_code_v2_active_response_is_keyed_by_native_session_id():
    def serve(_):
        return httpx.Response(200, json={"data": {"ses_running": {"type": "running"}}})

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as client:
        runtime = OpenCode(client, "2.5.0")
        assert await runtime.active("ses_running")
        assert not await runtime.active("ses_idle")


@pytest.mark.asyncio
async def test_native_opencode_activity_discovery_never_prompts_or_resumes():
    running = {"ses_run": {"type": "running"}}
    messages = [{"id": "msg_user", "time": {"created": 3100}, "type": "user"}]

    def serve(request):
        assert request.method == "GET"
        path = request.url.path
        if path == "/api/session":
            rows = [
                {"id": key, "location": {"directory": "/work"}} for key in ("ses_idle", "ses_run")
            ]
            return httpx.Response(200, json={"data": rows, "cursor": {"next": None}})
        if path == "/api/session/active":
            return httpx.Response(200, json={"data": running})
        if path.endswith("/message"):
            return httpx.Response(200, json={"data": messages})
        if path.endswith("/permission"):
            return httpx.Response(200, json={"data": [{"id": "perm_check"}]})
        assert path.endswith("/form")
        return httpx.Response(404)

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(serve)
    ) as client:
        remote = OpenCode(client, "2.6.7")
        tool = OpenCodeConnector()
        rows, _ = await tool.directory(remote, None, False)
        assert [row["activity"] for row in rows] == [None, "active"]
        assert await tool.observe(remote, "ses_idle") is None
        observed = await tool.observe(remote, "ses_run")
        assert observed.steerable_id == "msg_user"
        assert observed.waiting_for_input and observed.started_at_ms == 3100
        messages.insert(0, {"id": "msg_assistant", "type": "assistant", "content": []})
        assert (await tool.observe(remote, "ses_run")).revision != observed.revision
        running.clear()
        assert await tool.observe(remote, "ses_run") is None


@pytest.mark.asyncio
async def test_open_code_stream_keeps_deltas_bound_to_the_delivered_prompt():
    from asyncio import Event

    from jet.connectors.opencode.adapter import follow_opencode

    class Stream:
        async def events(self):
            yield {"type": "server.connected"}
            for kind, session, fields in (
                ("text.delta", "wanted", {"delta": "old text"}),
                ("inbox.delivered", "wanted", {"inboxID": "msg_wanted"}),
                ("text.delta", "other", {"delta": "other thread"}),
                ("text.delta", "wanted", {"delta": "wanted text"}),
                ("inbox.delivered", "wanted", {"inboxID": "msg_follow"}),
                ("text.delta", "wanted", {"delta": "after follow-up"}),
                ("execution.succeeded", "wanted", {}),
                ("text.delta", "wanted", {"delta": "next turn"}),
            ):
                yield {"type": f"session.{kind}", "data": {"sessionID": session, **fields}}

    key = UUID(int=1)
    turn = {"reply": "", "prompts": {"msg_follow": key}, "waiting": {key: "follow"}}
    ready = Event()
    await follow_opencode(Stream(), "wanted", "msg_wanted", turn, ready)
    assert ready.is_set()
    assert turn["reply"] == "after follow-up"
    assert not turn["waiting"] and turn["input_revision"] == str(key)
