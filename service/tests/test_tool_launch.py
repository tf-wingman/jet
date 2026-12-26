import json
import tomllib

from jet.tools import launch

TOOLS = [
    {"kind": "mcp", "name": "docs_private", "approval": "ask", "token": "secret"},
    {"kind": "mcp", "name": "docs", "approval": "allow"},
    {"kind": "lane", "name": "chrome_04"},
    {"kind": "skill", "name": "review", "body": "local"},
    {"kind": "provider", "provider": "codex", "identifier": "test@local", "active": False},
    {"kind": "provider", "provider": "opencode", "identifier": "test", "active": False},
]


def test_codex_overrides_are_dotted_and_exclude_secret_bindings():
    config = launch.codex(TOOLS, "/tmp/a b", "python")
    assert config["plugins.test@local.enabled"] is False
    assert config["mcp_servers.jet-docs"]["default_tools_approval_mode"] == "approve"
    assert config["mcp_servers.jet-chrome_04"]["default_tools_approval_mode"] == "prompt"
    assert config["mcp_servers.jet--skills"]["args"] == [
        "-I",
        "-S",
        "/tmp/a b/gateway.py",
        "--skills",
    ]
    assert "secret" not in json.dumps(config)
    assert launch.codex([], ".", "python") == {}


def test_opencode_policy_denies_other_jet_servers_and_preserves_most_specific_approval():
    config = launch.opencode(TOOLS, "/profile", "python3", "thread1")
    assert "plugins" not in config and "skills" not in config
    assert config["permissions"][0]["effect"] == "deny"
    assert config["permissions"][-1]["action"] == "jet-thread1-docs_private_*"
    assert config["permissions"][-1]["effect"] == "ask"
    assert config["mcp"]["servers"]["jet-thread1-docs"]["command"][-1] == "docs"
    assert "secret" not in json.dumps(config)
    cli = launch.opencode(TOOLS, "/profile", "python3")
    assert cli["plugins"] == ["-test"]
    assert cli["skills"] == ["/profile/skills"]
    assert launch.opencode([], ".", "python") == {}


def test_launcher_merges_process_content_and_escapes_codex_arguments():
    profile = {"tools": TOOLS, "provider": "codex"}
    env = {"OPENCODE_CONFIG_CONTENT": '{"mcp":{"servers":{"existing":{}}},"plugins":["old"]}'}
    root = '/tmp/"Jet" files'
    argv = launch.command(profile, root, "/usr/bin/python3", env)
    assert argv[0:2] == ["codex", "-c"]
    parsed = tomllib.loads("value=" + argv[2].split("=", 1)[1])
    assert parsed["value"]["args"][2] == root + "/gateway.py"
    assert "plugins.test@local.enabled=false" in argv
    profile["provider"] = "opencode"
    assert launch.command(profile, root, "python3", env) == ["opencode", "--standalone"]
    content = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert content["plugins"] == ["old", "-test"]
    assert {"existing", "jet-cli-docs"} <= content["mcp"]["servers"].keys()
    assert "secret" not in env["OPENCODE_CONFIG_CONTENT"]
