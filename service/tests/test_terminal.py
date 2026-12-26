import asyncio
import shlex

import pytest
from test_tools import target

from jet.state import Conflict
from jet.terminal import open_terminal, shell


async def until(read, marker):
    received = b""
    async with asyncio.timeout(4):
        while marker not in received:
            data = await read()
            assert data, received
            received += data
    return received


@pytest.mark.asyncio
async def test_interactive_shell_cwd_resize_interrupt_and_exit(monkeypatch, tmp_path):
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PS1", "JET> ")
    async with open_terminal(target(), str(tmp_path)) as terminal:
        await terminal.write(b"pwd; stty size\n")
        assert str(tmp_path).encode() in await until(terminal.read, b"24 80")
        terminal.resize(112, 31)
        await terminal.write(b"stty size; sh -c 'echo ready-$$; exec sleep 30'\n")
        assert b"31 112" in await until(terminal.read, b"\r\nready-")
        await terminal.write(b"\x03")
        await until(terminal.read, b"JET> ")
        await terminal.write(b"printf 'still-%s\\n' running\n")
        await until(terminal.read, b"still-running")
        with pytest.raises(ValueError):
            terminal.resize(0, 12)
        await terminal.write(b"exit\n")
        async with asyncio.timeout(4):
            while await terminal.read():
                pass


def test_terminal_only_on_verified_direct_routes():
    for changes in [{"transport": "paired"}, {"session_id": None}]:
        with pytest.raises(Conflict):
            shell(target(**changes), "/repo")
    with pytest.raises(ValueError):
        shell(target(), "relative")
    path = "/repo/a'b with spaces"
    remote = target(transport="ssh", alias="user@host")
    argv, cwd = shell(remote, path)
    assert argv[:2] == ["ssh", "-tt"] and cwd is None
    assert argv[-2] == "user@host" and "ForwardAgent=no" in argv
    assert "cd " + shlex.quote(path) in argv[-1]
    assert str(remote.session_id) in argv[-1]
