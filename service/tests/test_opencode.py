from uuid import UUID

import httpx
import pytest

from air_command.opencode import OpenCode, OpenCodeError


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
