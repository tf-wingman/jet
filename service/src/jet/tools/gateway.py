"""MCP entry point installed in a private Jet profile. Python 3.9+ standard library only."""

import json
import os
import re
import sys
from pathlib import Path


def credential(root, name):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name):
        raise ValueError("Invalid credential name.")
    path = root / "credentials" / name
    info = path.lstat()
    if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Insecure credential file.")
    return path.read_text(encoding="utf-8")


def start(root, name):
    # Resolve at start so a removed assignment cannot be restarted from stale provider config.
    profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    tool = next(item for item in profile["tools"] if item["name"] == name)
    if tool["kind"] != "mcp":
        raise ValueError("Unknown tool.")
    argv = tool["argv"]
    environment = dict(os.environ)
    for key, binding in tool["env"].items():
        environment[key] = credential(root, binding)
    os.execvpe(argv[0], argv, environment)


if __name__ == "__main__":
    try:
        start(Path(__file__).resolve().parent, sys.argv[1])
    except (OSError, ValueError, KeyError, IndexError, StopIteration):
        sys.exit("Jet could not start the MCP server. Check its configuration and credentials.")
