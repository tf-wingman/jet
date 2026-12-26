import json

import httpx
import pytest

from jet.connectors.opencode.client import OpenCode
from jet.connectors.opencode.tools import registered
from jet.state import Conflict


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome", ["success", "failed", "concurrent", "appended", "edited", "active", "error"]
)
async def test_temporary_mcp_registration_and_permissions(outcome):
    path = "/api/session/ses_1"
    original = [{"action": "edit", "resource": "*", "effect": "ask"}]
    added = {"action": "read", "resource": "src/*", "effect": "allow"}
    expected = original
    session = {"id": "ses_1", "permissions": original, "location": {"directory": "/a b"}}
    requests = []
    rules = [{"action": "jet-x_*", "resource": "*", "effect": "ask"}]
    config = {"type": "local", "command": ["python3", "gateway.py", "x", "ses_1"]}
    overlay = {"permissions": rules, "mcp": {"servers": {"jet-x": config}}}

    def respond(request):
        url = request.url.path
        if url == path and request.method == "GET":
            return httpx.Response(200, json={"data": session})
        if url == "/api/session/active":
            return httpx.Response(200, json={"data": {"ses_1": {}} if outcome == "active" else {}})
        requests.append(request.method)
        if request.method == "PATCH":
            assert url == path
            session.update(json.loads(request.content))
            return httpx.Response(204)
        assert request.url.params["location[directory]"] == "/a b"
        if url == "/api/mcp":
            status = "failed" if outcome == "failed" else "connected"
            return httpx.Response(
                200, json={"data": [{"name": "jet-x", "status": {"status": status}}]}
            )
        assert url == "/api/experimental/mcp/jet-x"
        if request.method == "PUT":
            assert json.loads(request.content) == {"config": config}
        return httpx.Response(204)

    async with httpx.AsyncClient(
        base_url="http://localhost", transport=httpx.MockTransport(respond)
    ) as client:
        remote = OpenCode(client, "2.6.7")
        try:
            async with registered(remote, "ses_1", overlay):
                if outcome == "active":
                    assert not requests
                    return
                assert outcome != "failed"
                assert session["permissions"] == original + rules
                if outcome == "concurrent":
                    session["permissions"] = []
                    expected = []
                if outcome == "appended":
                    session["permissions"].append(added)
                    expected = [*original, added]
                if outcome == "edited":
                    session["permissions"][0] = added
                    expected = [added]
                if outcome == "error":
                    raise RuntimeError("Turn stopped")
        except Conflict:
            assert outcome == "failed"
        except RuntimeError:
            assert outcome == "error"
        assert requests[:4] == ["PATCH", "PUT", "GET", "DELETE"]
        assert session["permissions"] == expected
