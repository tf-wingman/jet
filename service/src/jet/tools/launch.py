"""Provider overlays for Jet and its optional standalone launcher (Python 3.9+)."""

import json
import os
import sys
from pathlib import Path


def gateways(tools, root, python):
    base = [python, "-I", "-S", str(Path(root) / "gateway.py")]
    if any(tool["kind"] == "skill" for tool in tools):
        yield "-skills", [*base, "--skills"], "allow"
    for tool in tools:
        if tool["kind"] in ("mcp", "lane"):
            yield tool["name"], [*base, tool["name"]], tool.get("approval", "ask")


def codex(tools, root, python):
    config = {}
    for name, argv, approval in gateways(tools, root, python):
        config["mcp_servers.jet-" + name] = {
            "command": argv[0],
            "args": argv[1:],
            "default_tools_approval_mode": "approve" if approval == "allow" else "prompt",
        }
    for tool in tools:
        if tool["kind"] == "provider" and tool["provider"] == "codex":
            config["plugins." + tool["identifier"] + ".enabled"] = tool["active"]
    return config


def toml(value):
    # Overlay keys are fixed here. Arguments and paths are always literal values.
    if isinstance(value, dict):
        return "{" + ", ".join(k + "=" + toml(v) for k, v in value.items()) + "}"
    return json.dumps(value, ensure_ascii=False)


def command(profile, root, python, env):
    tools = profile["tools"]
    if profile["provider"] == "codex":
        argv = ["codex"]
        for key, value in codex(tools, root, python).items():
            argv.extend(["-c", key + "=" + toml(value)])
        return argv
    if profile["provider"] != "opencode":
        raise ValueError("Unsupported provider.")
    overlay = opencode(tools, root, python)
    if overlay:
        config = json.loads(env.get("OPENCODE_CONFIG_CONTENT", "{}"))
        for key, value in overlay.items():
            if key == "mcp":
                servers = config.setdefault("mcp", {}).setdefault("servers", {})
                servers.update(value["servers"])
            else:
                config.setdefault(key, []).extend(value)
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
    return ["opencode", "--standalone"]


def opencode(tools, root, python, scope="cli", session=None):
    servers = {}
    rules = []
    for name, argv, approval in gateways(tools, root, python):
        server = f"jet-{scope}-{name}"
        if session:
            argv.append(session)
        servers[server] = {"type": "local", "command": argv, "protocol": "legacy"}
        rules.append({"action": server + "_*", "resource": "*", "effect": approval})
    config = {}
    if servers:
        # Directory-level registrations can coexist. Last matching permission wins.
        config["mcp"] = {"servers": servers}
        config["permissions"] = [
            {"action": "jet-*", "resource": "*", "effect": "deny"},
            *sorted(rules, key=lambda rule: len(rule["action"])),
        ]
    if scope == "cli":
        plugins = [
            ("" if tool["active"] else "-") + tool["identifier"]
            for tool in tools
            if tool["kind"] == "provider" and tool["provider"] == "opencode"
        ]
        if plugins:
            config["plugins"] = plugins
        if any(tool["kind"] == "skill" for tool in tools):
            config["skills"] = [str(Path(root) / "skills")]
    return config


if __name__ == "__main__":
    directory = Path(__file__).resolve().parent
    try:
        profile = json.loads((directory / "profile.json").read_text(encoding="utf-8"))
        args = command(profile, directory, sys.executable, os.environ)
        if args[0] == "opencode" and sys.argv[1:2] == ["serve"]:
            args = ["opencode"]
        os.execvp(args[0], [*args, *sys.argv[1:]])
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        sys.exit("Cannot start this Jet profile. Check the provider and sync tools again.")
