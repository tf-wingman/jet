"""Runs on a Jet session host under Python 3.9+, with no installed Jet package."""

import fcntl
import hashlib
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

LANE_HELPER = "/usr/local/bin/chrome-lane"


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


def provider_root(provider):
    home = Path.home()
    if provider == "codex":
        return Path(os.environ.get("CODEX_HOME", home / ".codex"))
    return Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "opencode"


def skill_roots(provider):
    return (provider_root(provider), Path.home() / ".agents")


def read_skill(provider, name):
    """Read one explicitly selected SKILL.md. Do not follow links or process references."""
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", name):
        return None
    limit = 320 * 1024
    for root in skill_roots(provider):
        try:
            with ExitStack() as stack:
                directory = None
                for part in (root, "skills", name):
                    directory = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory
                    )
                    stack.callback(os.close, directory)
                fd = os.open(
                    "SKILL.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
                )
                with os.fdopen(fd, "rb") as stream:
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        return None
                    payload = stream.read(limit + 1)
                    return payload.decode("utf-8-sig") if len(payload) <= limit else None
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError):
            return None
    return None


def inventory(provider):
    base = provider_root(provider)
    warning = None
    try:
        config = native_config(provider, base)
        if not isinstance(config, dict):
            raise TypeError("Unexpected settings format.")
    except (ValueError, TypeError, OSError, ImportError):
        config = {}
        warning = "Could not read provider settings. Codex discovery needs Python 3.11+."
    items = {}

    def add(kind, name, enabled=True, **details):
        if isinstance(name, str) and re.fullmatch(r"[@A-Za-z0-9_.-]+(?:/[\w.@-]+)?", name):
            items[kind, name] = {"kind": kind, "name": name, "enabled": bool(enabled), **details}

    def mapping(value):
        return value if isinstance(value, dict) else {}

    if provider == "codex":
        servers = mapping(config.get("mcp_servers"))
        for name, options in mapping(config.get("plugins")).items():
            if name != "_default" and isinstance(options, dict):
                add("provider", name, options.get("enabled", True))
    else:
        servers = dict(mapping(config.get("mcp")))
        servers.update(mapping(servers.pop("servers", {})))
        for key in ("plugin", "plugins"):
            specs = config.get(key)
            for spec in specs if isinstance(specs, list) else []:
                if isinstance(spec, list) and spec:
                    spec = spec[0]
                name = spec.get("package") if isinstance(spec, dict) else spec
                if isinstance(name, str):
                    add("provider", name.removeprefix("-"), not name.startswith("-"))
            for script in (base / key).glob("*"):
                if script.suffix in (".ts", ".js", ".mjs") and script.is_file():
                    add("provider", script.name, local=True)
    for name, spec in servers.items():
        if isinstance(spec, dict):
            enabled = spec.get("enabled", True) and not spec.get("disabled", False)
            add(
                "lane" if re.fullmatch(r"chrome_(0[1-9]|isolated|vault)", name) else "mcp",
                name,
                enabled,
            )
    for root in skill_roots(provider):
        for skill in (root / "skills").glob("*/SKILL.md"):
            if not skill.parent.name.startswith(".") and skill.is_file():
                add("skill", skill.parent.name)
    return {
        "items": [items[key] for key in sorted(items)],
        "warning": warning,
        "lane_helper": os.access(LANE_HELPER, os.X_OK),
    }


def lanes(assigned):
    """Report contention for explicitly assigned lanes without exposing tabs or owners."""
    available = os.access(LANE_HELPER, os.X_OK)
    claims = {}
    for name in assigned:
        if not available or not re.fullmatch(r"chrome_(0[1-9]|vault)", name):
            continue
        try:
            result = subprocess.run(
                [LANE_HELPER, "status", name.removeprefix("chrome_")],
                check=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=1.5,
            )
            status = json.loads(result.stdout)
            claims[name] = {
                "sessions": len(status["sessions"]),
                "tabs": len(status["tabs"]),
                "exclusive": bool(status.get("browser")),
            }
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
            claims[name] = None
    return {
        "helper": available,
        "npx": bool(shutil.which("npx")),
        "chromium": os.access("/usr/bin/chromium", os.X_OK),
        "claims": claims,
    }


def skill_file(root, name):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name):
        raise ValueError("Invalid skill name.")
    directory = root / "skills" / name
    private_directory(directory.parent)
    private_directory(directory)
    return directory / "SKILL.md"


def skill_text(tool):
    description = json.dumps(tool["description"], ensure_ascii=False)
    return f"---\nname: {tool['name']}\ndescription: {description}\n---\n\n{tool['body']}\n"


def private_text(path):
    try:
        info = path.lstat()
        if (
            path.is_symlink()
            or not path.is_file()
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            return None
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        return None


def installed_digest(root):
    """Verify the actual files before reporting a profile as synced."""
    manifest = root / "profile.json"
    if not manifest.exists() and not manifest.is_symlink():
        return None

    try:
        profile = json.loads(private_text(manifest))
        previous = profile.pop("digest")
        scripts = {
            name: private_text(root / name) for name in ("gateway.py", "lane.py", "launch.py")
        }
        version = json.dumps([profile, scripts], sort_keys=True).encode()
        if hashlib.sha256(version).hexdigest() != previous:
            return "changed"
        for item in profile["tools"]:
            if item["kind"] == "skill":
                name = item["name"]
                if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name):
                    return "changed"
                path = root / "skills" / name / "SKILL.md"
                if path.parent.is_symlink() or private_text(path) != skill_text(item):
                    return "changed"
        return previous
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return "changed"


def install(root, request):
    profile = request["profile"]
    private_directory(root.parent)
    private_directory(root)
    with (root / ".sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        manifest = root / "profile.json"
        try:
            previous = json.loads(private_text(manifest) or "{}")
        except ValueError:
            previous = {}
        if not isinstance(previous, dict) or not isinstance(previous.get("tools"), list):
            previous = {}
        for name, source in request["scripts"].items():
            if name not in ("gateway.py", "lane.py", "launch.py"):
                raise ValueError("Unknown component.")
            path = root / name
            if private_text(path) != source:
                write_file(path, source)
        skills = set()
        for tool in profile["tools"]:
            if tool["kind"] == "skill":
                skills.add(tool["name"])
                path = skill_file(root, tool["name"])
                text = skill_text(tool)
                if private_text(path) != text:
                    write_file(path, text)
        for old in previous.get("tools", []):
            if (
                isinstance(old, dict)
                and old.get("kind") == "skill"
                and isinstance(old.get("name"), str)
                and old["name"] not in skills
            ):
                path = skill_file(root, old["name"])
                path.unlink(missing_ok=True)
                if not any(path.parent.iterdir()):
                    path.parent.rmdir()
        if profile != previous:
            write_file(manifest, json.dumps(profile))
    return {
        "root": str(root),
        "python": sys.executable,
        "digest": profile["digest"],
        **credentials(root, {}),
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
    elif request["action"] == "skill":
        result = {"content": read_skill(provider, request["name"])}
    elif request["action"] == "lanes":
        result = lanes(request["assigned"])
    elif request["action"] == "sync":
        result = install(root, request)
    elif request["action"] == "status":
        result = {"digest": installed_digest(root), **credentials(root, {})}
    else:
        raise ValueError("Unknown operation.")
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1])
