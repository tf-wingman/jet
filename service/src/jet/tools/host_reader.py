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
    else:
        raise ValueError("Unknown operation.")
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1])
