import os
import pwd

import pytest
from test_sharing import local_client
from test_tools import target

from jet.server import application
from jet.state import Conflict, State
from jet.tools import host


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    local = target(account=pwd.getpwuid(os.getuid()).pw_name, hostname=os.uname().nodename)
    directory = tmp_path / ".local/state/jet/session-ids"
    directory.mkdir(parents=True)
    (directory / local.provider).write_text(str(local.session_id) + "\n")
    return local


@pytest.mark.asyncio
async def test_credentials_stay_on_the_verified_account(session, tmp_path):
    assert await host.request(session, "credentials") == {"credentials": []}
    result = await host.request(session, "credentials", name="docs", value="test secret")
    assert result == {"credentials": ["docs"]}
    path = tmp_path / ".local/state/jet/tools" / str(session.session_id) / "credentials/docs"
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text() == "test secret"
    assert "test secret" not in str(await host.request(session, "credentials"))
    await host.request(session, "credentials", name="docs", value="new")
    assert path.read_text() == "new"
    await host.request(session, "credentials", name="docs")
    assert not path.exists()
    assert not (tmp_path / ".codex").exists()
    assert not (tmp_path / ".config").exists()


@pytest.mark.asyncio
async def test_refuse_wrong_account_or_paired_target(session, tmp_path):
    for changes in [{"account": "another"}, {"transport": "paired"}, {"session_id": None}]:
        with pytest.raises(Conflict):
            await host.request(
                session.model_copy(update=changes), "credentials", name="x", value="x"
            )
    assert not (tmp_path / ".local/state/jet/tools").exists()


@pytest.mark.asyncio
async def test_credential_routes_never_return_values(session, tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    path = tmp_path / "jet.sock"
    route = f"tools/{session.id}/credentials"
    async with local_client(application(state, None, 3456, path), path) as client:
        invalid = await client.put(route + "/key", json={"value": "secret\nline"})
        assert invalid.status_code == 422 and "secret" not in invalid.text
        saved = await client.put(route + "/key", json={"value": "secret"})
        assert saved.raise_for_status().json() == {"credentials": ["key"]}
        assert (await client.get(route)).json() == saved.json()
        assert "secret" not in (await client.get("tools")).text
        assert (await client.delete(route + "/key")).json() == {"credentials": []}
        state.save_target(session.model_copy(update={"registration": "disabled"}))
        assert (await client.get(route)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["opencode", "codex"])
async def test_inventory_is_read_only_and_reports_names_only(
    session, tmp_path, monkeypatch, provider
):
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    session = session.model_copy(update={"provider": provider})
    (tmp_path / ".local/state/jet/session-ids" / provider).write_text(str(session.session_id))
    if provider == "codex":
        path = tmp_path / ".codex/config.toml"
        data = """
[mcp_servers.chrome_01]
command = "secret"
[mcp_servers.docs]
url = "https://secret"
enabled = false
[plugins."sample@local"]
enabled = true
"""
    else:
        path = tmp_path / ".config/opencode/opencode.jsonc"
        data = """{ // support comments
          "mcp": {"servers": {"chrome_01": {"command": ["secret"]},
                  "docs": {"url": "https://secret", "disabled": true},}},
          "plugins": [{"package": "sample@local", "options": {"key":"secret"}}],
        }"""
    skill = path.parent / "skills/test/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("secret skill text")
    path.write_text(data)
    inventory = await host.request(session, "inventory")
    assert inventory["items"] == [
        {"kind": "lane", "name": "chrome_01", "enabled": True},
        {"kind": "mcp", "name": "docs", "enabled": False},
        {"kind": "provider", "name": "sample@local", "enabled": True},
        {"kind": "skill", "name": "test", "enabled": True},
    ]
    assert "secret" not in str(inventory)
    assert path.read_text() == data
    assert not (tmp_path / ".local/state/jet/tools").exists()
