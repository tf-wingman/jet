import asyncio
from uuid import uuid4

import pytest

from jet import ssh
from jet.runtime import Runtime
from jet.state import Conflict, SshSettings, State, Target


@pytest.mark.asyncio
async def test_concurrent_enrollment_persists_one_id_per_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home with spaces"))
    results = await asyncio.gather(
        *(ssh.session_identity(None, "codex", uuid4()) for _ in range(6))
    )
    assert len(set(results)) == 1
    assert await ssh.session_identity(None, "codex", None) == results[0]
    assert (await ssh.session_identity(None, "opencode", uuid4()))[2] != results[0][2]
    path = tmp_path / "home with spaces/.local/state/jet/session-ids/codex"
    assert path.stat().st_mode & 0o077 == 0
    path.write_text("broken")
    with pytest.raises(ssh.SshError):
        await ssh.session_identity(None, "codex", uuid4())
    assert path.read_text() == "broken"


@pytest.mark.asyncio
async def test_a_changed_legacy_address_cannot_register_on_a_different_host(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(ssh.SshError, match="different account or host"):
        await ssh.session_identity(None, "codex", uuid4(), ("other-account", "former-host"))
    assert not (tmp_path / ".local/state/jet/session-ids").exists()


@pytest.mark.asyncio
async def test_second_route_upgrades_an_unopened_legacy_session(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    account, host = (await ssh.command(None, "id -un && uname -n")).splitlines()
    state = State(tmp_path / "config", tmp_path / "state")
    old = state.add(
        Target(
            id=uuid4(),
            label="Saved",
            transport="local",
            provider="codex",
            account=account,
            hostname=host,
            version="1",
        )
    )
    runtime = Runtime(state)
    alias = SshSettings(label="Remote", alias="dev", provider="codex")

    async def probe(settings):
        return Target(
            id=uuid4(), **settings.model_dump(), account=account, hostname=host, version="1"
        )

    command = ssh.command
    monkeypatch.setattr(ssh, "command", lambda _, script: command(None, script))
    monkeypatch.setattr(runtime, "probe", probe)
    saved = await runtime.register(alias)
    assert saved.id == old.id == saved.session_id
    assert saved.public()["routes"] == ["local", "ssh"]
    assert list(state.targets) == [old.id]


@pytest.mark.asyncio
async def test_new_route_preserves_handle_and_history_and_checks_binding(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    account, host, sid = await ssh.session_identity(None, "codex", uuid4())
    state = State(tmp_path / "config", tmp_path / "state")
    old = state.add(
        Target(
            id=uuid4(),
            provider="codex",
            label="Home",
            transport="local",
            account=account,
            hostname=host,
            version="1",
        )
    )
    state.change_settings(old.id, "thread", {"model": "test"})
    runtime = Runtime(state)
    # Accessing a legacy profile adopts the host's existing identity.
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def connect(settings):
        yield object()

    monkeypatch.setattr(old.connector, "connect", connect)
    async with runtime.remote(old):
        pass
    upgraded = state.targets[old.id]
    assert upgraded.session_id == sid
    target = state.add(
        upgraded.model_copy(
            update={
                "id": sid,
                "alias": "ssh-alias",
                "transport": "ssh",
            }
        )
    )
    assert target.id == old.id
    assert target.public()["routes"] == ["local", "ssh"]
    reopened = State(tmp_path / "config", tmp_path / "state")
    assert list(reopened.targets) == [old.id]
    assert reopened.settings(old.id, "thread")["model"] == "test"
    assert await runtime.verify(target) == sid
    (tmp_path / ".local/state/jet/session-ids/codex").write_text(str(uuid4()))
    with pytest.raises(Conflict, match="different session"):
        await runtime.verify(target)
