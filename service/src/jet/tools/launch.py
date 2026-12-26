"""Provider overlays for Jet and its optional standalone launcher (Python 3.9+)."""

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


def opencode(tools, root, python, scope="cli"):
    servers = {}
    rules = []
    for name, argv, approval in gateways(tools, root, python):
        server = f"jet-{scope}-{name}"
        servers[server] = {"type": "local", "command": argv}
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
