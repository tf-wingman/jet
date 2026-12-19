import asyncio

import pytest

from jet import ssh


@pytest.mark.parametrize("alias", ["endurance", "user@node.example", "coding_lab"])
def test_aliases_keep_installed_ssh_config_in_use(alias):
    assert ssh.validate_alias(alias) == alias


@pytest.mark.parametrize("alias", ["-oProxyCommand=echo", "host option", "a;b", "a\nb", ""])
def test_ssh_rejects_arguments_and_shell_metacharacters(alias):
    with pytest.raises(ValueError):
        ssh.validate_alias(alias)


@pytest.mark.asyncio
async def test_workspace_resolves_a_path_with_shell_characters(monkeypatch):
    async def command(alias, command):
        assert alias == "example"
        assert command == "cd '/tmp/Project; $(false)' && pwd -P"
        return "/tmp/real directory\n"

    monkeypatch.setattr(ssh, "command", command)
    assert await ssh.workspace("example", "/tmp/Project; $(false)") == "/tmp/real directory"


@pytest.fixture
def tool_host(tmp_path, monkeypatch):
    """Emulate a host whose login shell adds a private directory to PATH."""
    ordinary = tmp_path / "bin"
    tools = tmp_path / "extra tools"
    ordinary.mkdir()
    tools.mkdir()
    shell = tmp_path / "account shell"
    shell.write_text(
        "#!/bin/sh\n"
        'test "$1" = -lc || exit 2\n'
        'echo "Welcome to this host"\n'
        'export PATH="$TOOLS:$PATH"\n'
        'exec /bin/sh -c "$2"\n'
    )
    shell.chmod(0o700)

    async def command(alias, script):
        assert alias == "example"
        process = await asyncio.create_subprocess_exec(
            "/bin/sh",
            "-c",
            script,
            cwd=tmp_path,
            env={"SHELL": str(shell), "PATH": str(ordinary), "TOOLS": str(tools)},
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode:
            raise ssh.SshError(stderr.decode())
        return stdout.decode()

    monkeypatch.setattr(ssh, "command", command)
    return ordinary, tools


@pytest.mark.asyncio
async def test_tool_command_uses_login_path_and_preserves_only_tool_output(tool_host):
    _, tools = tool_host
    executable = tools / "example-cli"
    executable.write_text('#!/bin/sh\nprintf "%s" "$1"\n')
    executable.chmod(0o700)
    argument = "project 'one' $(echo injected); echo extra"
    assert await ssh.tool_command("example", (executable.name, argument)) == argument


@pytest.mark.asyncio
async def test_tool_command_does_not_retry_failed_executables_in_a_login_shell(tool_host):
    ordinary, tools = tool_host
    executable = ordinary / "example-cli"
    executable.write_text('#!/bin/sh\necho "runtime failed" >&2\nexit 127\n')
    executable.chmod(0o700)
    alternate = tools / executable.name
    alternate.write_text("#!/bin/sh\nexit 0\n")
    alternate.chmod(0o700)
    with pytest.raises(ssh.SshError, match="runtime failed"):
        await ssh.tool_command("example", (executable.name, "start"))
