import pytest

from air_command import ssh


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
