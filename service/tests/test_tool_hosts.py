import asyncio
import json
import os
import pwd
from contextlib import nullcontext
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from test_sharing import local_client
from test_tools import target

from jet.connectors.codex.client import Codex
from jet.connectors.opencode.client import OpenCode
from jet.runtime import Runtime
from jet.server import application
from jet.state import Conflict, State
from jet.tools import host
from jet.tools.library import Assignment, Library, Store
from jet.tools.sync import configure


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    local = target(account=pwd.getpwuid(os.getuid()).pw_name, hostname=os.uname().nodename)
    directory = tmp_path / ".local/state/jet/session-ids"
    directory.mkdir(parents=True)
    (directory / local.provider).write_text(str(local.session_id) + "\n")
    return local


@pytest.mark.asyncio
async def test_codex_injects_per_connection_overrides_and_checks_credentials(session, tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    remote = Codex(None)
    remote.call = AsyncMock(return_value={"thread": {"id": "thread", "cwd": "/repo"}})
    await configure(state, session, remote)
    await remote.create("/repo", "", None)
    assert "config" not in remote.call.await_args.args[1]
    tool = {"name": "docs", "kind": "mcp", "argv": ["docs"], "env": {"API_KEY": "key"}}
    Store(state).save(Library(items=[Assignment(tool=tool, sessions=[session.session_id])]))
    with pytest.raises(Conflict, match="key"):
        await configure(state, session, remote)
    await host.request(session, "credentials", name="key", value="private")
    await configure(state, session, remote)
    await remote.create("/repo", "", "test")
    await remote.resume("thread", "/repo")
    for call in remote.call.await_args_list[-2:]:
        assert "mcp_servers.jet-docs" in call.args[1]["config"]
        assert "private" not in str(call)
    assert Codex(None).jet_tools == {}


@pytest.mark.asyncio
async def test_fork_and_compact_apply_tools_to_persistent_codex_threads(session, tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    runtime = Runtime(state)
    remote = Codex(None)
    runtime.remote = lambda _: nullcontext(remote)
    item = Assignment(tool={"kind": "lane", "name": "chrome_02"}, sessions=[session.session_id])
    Store(state).save(Library(items=[item]))
    remote.rename = AsyncMock()
    remote.call = AsyncMock(return_value={"thread": {"id": "child", "cwd": "/work"}})
    await runtime.command(session, "parent", uuid4(), "fork")
    fork = remote.call.await_args.args[1]
    assert "mcp_servers.jet-chrome_02" in fork["config"]
    remote.jet_tools = {}
    remote.read_thread = AsyncMock(
        return_value={"id": "parent", "cwd": "/work", "status": {"type": "idle"}}
    )
    remote.resume = AsyncMock()
    await runtime.command(session, "parent", uuid4(), "compact")
    remote.resume.assert_awaited_once_with("parent", "/work")
    assert remote.jet_tools == fork["config"]


@pytest.mark.asyncio
async def test_concurrent_turns_cannot_publish_a_stale_assignment(session, tmp_path, monkeypatch):
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    store = Store(state)
    draft = store.save(
        Library(
            items=[
                Assignment(
                    tool={"kind": "lane", "name": "chrome_01"}, sessions=[session.session_id]
                )
            ]
        )
    )
    requests = []
    first = asyncio.Event()
    resume = asyncio.Event()
    original = host.request

    async def pause(target, action, **fields):
        requests.append(fields["profile"]["tools"])
        if len(requests) == 1:
            first.set()
            await resume.wait()
        return await original(target, action, **fields)

    monkeypatch.setattr(host, "request", pause)
    a, b = Codex(None), Codex(None)
    pending = asyncio.create_task(configure(state, session, a))
    await asyncio.wait_for(first.wait(), timeout=2)
    draft.items.clear()
    store.save(draft)
    second = asyncio.create_task(configure(state, session, b))
    await asyncio.sleep(0)
    resume.set()
    await asyncio.gather(pending, second)
    assert requests == [[{"kind": "lane", "name": "chrome_01"}], []]
    assert not store.installed()
    assert not a.jet_tools and not b.jet_tools


@pytest.mark.asyncio
async def test_bulk_sync_is_scoped_and_retries_only_pending_hosts(session, tmp_path, monkeypatch):
    state = State(tmp_path / "config", tmp_path / "state")
    local = state.add(session)
    other = state.add(target(hostname="other"))
    state.add(target(hostname="unchosen"))
    path = tmp_path / "jet.sock"
    original = host.request
    calls = []

    async def request(target, action, **fields):
        calls.append(target.id)
        if target.id == other.id:
            raise Conflict("Host unavailable")
        return await original(target, action, **fields)

    monkeypatch.setattr(host, "request", request)
    async with local_client(application(state, None, 3456, path), path) as client:
        item = {
            "tool": {"kind": "lane", "name": "chrome_01"},
            "sessions": [str(local.session_id), str(other.session_id)],
        }
        saved = (await client.put("tools", json={"items": [item]})).raise_for_status().json()
        changes = (await client.get("tools/pending")).json()["profiles"]
        assert changes == [str(local.id), str(other.id)] and not calls
        profiles = (await client.post("tools/sync")).raise_for_status().json()["profiles"]
        assert [row["synced"] for row in profiles] == [True, False]
        assert calls == [local.id, other.id]
        assert (await client.get("tools/pending")).json()["profiles"] == [str(other.id)]
        calls.clear()
        (await client.post("tools/sync")).raise_for_status()
        assert calls == [other.id]
        saved["items"].clear()
        (await client.put("tools", json=saved)).raise_for_status()
        assert (await client.get("tools/pending")).json()["profiles"] == [str(local.id)]
        (await client.post("tools/sync")).raise_for_status()
        assert (await client.get("tools/pending")).json()["profiles"] == []


@pytest.mark.asyncio
async def test_last_removal_is_published_once_even_after_a_restart(session, tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    store = Store(state)
    remote = Codex(None)
    root = tmp_path / ".local/state/jet/tools" / str(session.session_id)
    await configure(state, session, remote)
    assert not root.exists()
    item = Assignment(tool={"kind": "lane", "name": "chrome_01"}, sessions=[session.session_id])
    draft = store.save(Library(items=[item]))
    await configure(state, session, remote)
    assert remote.jet_tools
    assert str(session.session_id) in store.installed()
    draft.items[0].enabled = False
    store.save(draft)
    restarted = State(tmp_path / "config", tmp_path / "state")
    await configure(restarted, session, remote)
    assert not remote.jet_tools
    assert not store.installed()
    assert not json.loads((root / "profile.json").read_text())["tools"]
    (tmp_path / ".local/state/jet/session-ids/codex").unlink()
    await configure(restarted, session, remote)


@pytest.mark.asyncio
async def test_opencode_tools_are_unique_and_bound_to_the_calling_thread(session, tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    session = state.add(session.model_copy(update={"provider": "opencode"}))
    (tmp_path / ".local/state/jet/session-ids/opencode").write_text(str(session.session_id))
    tool = {"name": "docs", "kind": "mcp", "argv": ["docs"]}
    Store(state).save(Library(items=[Assignment(tool=tool, sessions=[session.session_id])]))
    names = set()
    for thread in ["ses_a", "ses_b"]:
        remote = OpenCode(None, "2.6.7")
        await configure(state, session, remote, thread)
        servers = remote.jet_tools["mcp"]["servers"]
        (name,) = servers
        assert name not in names
        names.add(name)
        assert servers[name]["command"][-2:] == ["docs", thread]
        assert remote.jet_tools["permissions"][-1] == {
            "action": name + "_*",
            "effect": "ask",
            "resource": "*",
        }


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
async def test_sync_distributes_assigned_skills_and_cleans_removals(session, tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    path = tmp_path / "jet.sock"
    route = f"tools/{session.id}"
    root = tmp_path / ".local/state/jet/tools" / str(session.session_id)
    items = [
        {
            "tool": {
                "kind": "skill",
                "name": "review",
                "description": "Review: changes",
                "body": "Review the diff.",
            }
        },
        {"tool": {"kind": "mcp", "name": "docs", "argv": ["docs"], "env": {"TOKEN": "secret"}}},
    ]
    for item in items:
        item["sessions"] = [str(session.session_id)]
    items.append({"tool": {"kind": "lane", "name": "chrome_vault"}})
    async with local_client(application(state, None, 3456, path), path) as client:
        draft = (await client.put("tools", json={"items": items})).raise_for_status().json()
        assert not (await client.get(route + "/status")).json()["current"]
        assert not root.exists()
        synced = (await client.post(route + "/sync")).raise_for_status().json()
        assert synced["current"] and synced["assigned"] == ["review", "docs"]
        assert synced["missing"] == ["secret"]
        assert (root / "gateway.py").is_file()
        skill = root / "skills/review/SKILL.md"
        assert 'description: "Review: changes"' in skill.read_text()
        assert "chrome_vault" not in (root / "profile.json").read_text()
        modified = skill.stat().st_mtime_ns
        await client.post(route + "/sync")
        assert skill.stat().st_mtime_ns == modified
        for component in (skill, root / "gateway.py"):
            component.unlink()
            check = (await client.get(route + "/status")).raise_for_status().json()
            assert not check["current"] and not check["launcher"]
            assert not component.exists()
            (await client.post(route + "/sync")).raise_for_status()
            assert component.is_file()
            assert (await client.get(route + "/status")).json()["current"]
        skill.chmod(0o644)
        (root / "profile.json").write_text("broken")
        assert not (await client.get(route + "/status")).json()["current"]
        (await client.post(route + "/sync")).raise_for_status()
        assert skill.stat().st_mode & 0o777 == 0o600
        assert (await client.get(route + "/status")).json()["current"]
        await client.put(route + "/credentials/secret", json={"value": "private"})
        assert not (await client.get(route + "/status")).json()["missing"]
        assert "private" not in (root / "profile.json").read_text()
        draft["items"] = []
        (await client.put("tools", json=draft)).raise_for_status()
        assert not (await client.get(route + "/status")).json()["current"]
        (await client.post(route + "/sync")).raise_for_status()
        assert not skill.exists()
        assert (root / "credentials/secret").read_text() == "private"
        assert (await client.post(f"tools/{uuid4()}/sync")).status_code == 404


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
    assert await host.request(session, "skill", name="test") == {"content": "secret skill text"}
    assert not (tmp_path / ".local/state/jet/tools").exists()


@pytest.mark.asyncio
async def test_review_one_discovered_skill_without_reading_links_or_writing_a_profile(
    session, tmp_path, monkeypatch
):
    monkeypatch.delenv("CODEX_HOME", raising=False)
    skill = tmp_path / ".agents/skills/review/SKILL.md"
    skill.parent.mkdir(parents=True)
    text = "---\nname: review\ndescription: Test\n---\nReview changes."
    skill.write_text(text)
    linked = tmp_path / ".codex/skills/linked"
    linked.mkdir(parents=True)
    (linked / "SKILL.md").symlink_to(skill)
    (linked.parent / "other").symlink_to(skill.parent)
    large = linked.parent / "large"
    large.mkdir()
    (large / "SKILL.md").write_text("x" * (320 * 1024 + 1))
    state = State(tmp_path / "config", tmp_path / "state")
    state.add(session)
    path = tmp_path / "jet.sock"
    base = f"tools/{session.id}/inventory/skills/"
    async with local_client(application(state, None, 3456, path), path) as client:
        result = await client.get(base + "review")
        assert result.raise_for_status().json() == {"content": text}
        assert result.headers["cache-control"] == "no-store"
        for name in ("linked", "other", "large", "unknown", ".private"):
            assert (await client.get(base + name)).status_code == 422
        assert (await host.request(session, "skill", name="../review"))["content"] is None
        assert not Store(state).load().items
        assert skill.read_text() == text
        assert not (tmp_path / ".local/state/jet/tools").exists()


@pytest.mark.asyncio
async def test_inventory_distinguishes_local_code_and_disabled_packages(
    tmp_path, session, monkeypatch
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    root = tmp_path / "opencode"
    (root / "plugins").mkdir(parents=True)
    (root / "plugins/browser-env.js").write_text("secret script")
    config = {
        "plugins": ["test", "-test"],
        "mcp": {"old": {"command": ["old"]}, "servers": {"new": {"command": ["new"]}}},
    }
    (root / "opencode.json").write_text(json.dumps(config))
    session = session.model_copy(update={"provider": "opencode"})
    (tmp_path / ".local/state/jet/session-ids/opencode").write_text(str(session.session_id))
    inventory = await host.request(session, "inventory")
    assert inventory["items"] == [
        {"kind": "mcp", "name": "new", "enabled": True},
        {"kind": "mcp", "name": "old", "enabled": True},
        {"kind": "provider", "name": "browser-env.js", "enabled": True, "local": True},
        {"kind": "provider", "name": "test", "enabled": False},
    ]
