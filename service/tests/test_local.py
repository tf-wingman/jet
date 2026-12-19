import json
from contextlib import asynccontextmanager
from hashlib import sha256
from uuid import uuid4

import pytest

from jet import ssh
from jet.attachments import Attachment, Files
from jet.connectors.codex import client as codex
from jet.connectors.opencode import client as opencode
from jet.state import SshSettings, Target


def test_local_requires_an_explicit_transport():
    assert SshSettings(label="SSH", alias="localhost", provider="codex").ssh_alias == "localhost"
    with pytest.raises(ValueError):
        SshSettings(label="Missing host", provider="codex")
    with pytest.raises(ValueError):
        SshSettings(label="Invalid", transport="local", alias="other", provider="codex")


@pytest.mark.asyncio
async def test_local_account_workspace_and_attachment_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setattr(ssh, "validate_alias", lambda _: pytest.fail("unexpected SSH"))
    settings = SshSettings(label="This machine", transport="local", provider="codex")
    tool = settings.connector
    account, hostname = await tool.identity(settings)
    target = Target(
        **settings.model_dump(), id=uuid4(), account=account, hostname=hostname, version="1"
    )
    assert target.public()["transport"] == "local"
    workspace = tmp_path / "project 'one'"
    workspace.mkdir()
    assert await tool.workspace(settings, str(workspace)) == str(workspace.resolve())
    files = Files(tmp_path)
    attachment = Attachment(filename="file.txt", hash=sha256(b"content").hexdigest())

    async def stream():
        yield b"content"

    await files.put(target, "thread", attachment.hash, stream())
    inputs = files.bind(target, "thread", [attachment])
    [(path, name)] = await tool.stage(files, target, inputs)
    assert name == "file.txt" and path.read_bytes() == b"content"
    assert not await tool.release(files, target, str(inputs[0][0].parent))
    assert await tool.release(files, target, str(path.parent))
    assert not path.exists() and inputs[0][0].exists()


@pytest.mark.asyncio
async def test_local_codex_uses_the_daemon_socket(tmp_path, monkeypatch):
    executable = tmp_path / "codex"
    info = {"status": "running", "socketPath": "/example.sock", "appServerVersion": "1"}
    executable.write_text(f"#!/bin/sh\necho '{json.dumps(info)}'\n")
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin")

    class Connected(Exception):
        pass

    def connect(path, **options):
        assert path == info["socketPath"]
        raise Connected

    monkeypatch.setattr(codex, "unix_connect", connect)
    with pytest.raises(Connected):
        async with codex.Codex.connect(None):
            pytest.fail()


@pytest.mark.asyncio
async def test_local_opencode_uses_loopback_without_a_proxy(monkeypatch):
    @asynccontextmanager
    async def connect(**options):
        assert options["base_url"] == "http://127.0.0.1:49374"
        assert options["transport"] is None and not options["trust_env"]
        assert options["auth"] == ("opencode", "secret")
        yield object()

    async def info(self, method, path):
        assert (method, path) == ("GET", "/api/info")
        return {"version": "2.0"}

    monkeypatch.setattr(opencode.httpx, "AsyncClient", connect)
    monkeypatch.setattr(opencode.OpenCode, "request", info)
    async with opencode.OpenCode.connect(None, 49374, "secret") as client:
        assert client.version == "2.0"
