"""Runs on a Jet session host under Python 3.9+, with no installed Jet package."""

import json
import os
import pwd
import re
import sys
import tempfile
from pathlib import Path


def private_directory(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Insecure Jet directory.")


def write_file(path, content):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def credentials(root, request):
    directory = root / "credentials"
    if "name" in request:
        name = request["name"]
        if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name):
            raise ValueError("Invalid credential name.")
        for path in (root.parent, root, directory):
            private_directory(path)
        if "value" in request:
            write_file(directory / name, request["value"])
        else:
            (directory / name).unlink(missing_ok=True)
    names = []
    if directory.exists():
        private_directory(directory)
        names = sorted(p.name for p in directory.iterdir() if not p.name.startswith("."))
    return {"credentials": names}


def native_config(provider, base):
    if provider == "codex":
        path = base / "config.toml"
        if not path.is_file():
            return {}
        import tomllib

        return tomllib.loads(path.read_text(encoding="utf-8"))
    for name in ("opencode.jsonc", "opencode.json"):
        path = base / name
        if path.is_file():
            # Keep comments and trailing commas inside quoted strings intact.
            value = re.sub(
                r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
                lambda m: m[0] if m[0].startswith('"') else "",
                path.read_text(encoding="utf-8"),
                flags=re.DOTALL,
            )
            return json.loads(
                re.sub(
                    r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])', lambda m: m[0] if m[0] != "," else "", value
                )
            )
    return {}


def inventory(provider):
    home = Path.home()
    if provider == "codex":
        base = Path(os.environ.get("CODEX_HOME", home / ".codex"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "opencode"
    warning = None
    try:
        config = native_config(provider, base)
    except (ValueError, OSError, ImportError):
        config = {}
        warning = "Could not read provider settings. Codex discovery needs Python 3.11+."
    items = []

    def add(kind, name, enabled=True):
        if isinstance(name, str) and re.fullmatch(r"[@A-Za-z0-9_.-]+(?:/[\w.@-]+)?", name):
            items.append({"kind": kind, "name": name, "enabled": bool(enabled)})

    if provider == "codex":
        servers = config.get("mcp_servers", {})
        for name, options in config.get("plugins", {}).items():
            if name != "_default" and isinstance(options, dict):
                add("provider", name, options.get("enabled", True))
    else:
        mcp = config.get("mcp", {})
        servers = mcp.get("servers", mcp)
        for spec in config.get("plugin", []) + config.get("plugins", []):
            if isinstance(spec, list) and spec:
                spec = spec[0]
            add("provider", spec.get("package") if isinstance(spec, dict) else spec)
        for script in (base / "plugins").glob("*"):
            if script.suffix in (".ts", ".js", ".mjs"):
                add("provider", script.name)
    for name, spec in servers.items():
        if isinstance(spec, dict):
            enabled = spec.get("enabled", True) and not spec.get("disabled", False)
            add(
                "lane" if re.fullmatch(r"chrome_(0[1-9]|isolated|vault)", name) else "mcp",
                name,
                enabled,
            )
    for parent in [base / "skills", home / ".agents/skills"]:
        for skill in parent.glob("*/SKILL.md"):
            if not skill.parent.name.startswith(".") and skill.is_file():
                add("skill", skill.parent.name)
    return {
        "items": sorted(items, key=lambda item: (item["kind"], item["name"])),
        "warning": warning,
        "lane_helper": os.access("/usr/local/bin/chrome-lane", os.X_OK),
    }


def main(provider):
    state = Path.home() / ".local/state/jet"
    session = (state / "session-ids" / provider).read_text().strip()
    identity = [pwd.getpwuid(os.getuid()).pw_name, os.uname().nodename, session]
    print(json.dumps(identity), flush=True)
    # Do not receive any user data until Jet accepts this process's identity.
    request = json.load(sys.stdin)
    root = state / "tools" / session
    if request["action"] == "credentials":
        result = credentials(root, request)
    elif request["action"] == "inventory":
        result = inventory(provider)
    else:
        raise ValueError("Unknown operation.")
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1])
