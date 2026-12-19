"""Self-contained so the same reader runs on an SSH host with stock Python 3."""

import json
import os
import stat
import sys
from pathlib import PurePosixPath

LIMIT = 256 * 1024


def read(workspace, name):
    root = PurePosixPath(workspace)
    path = PurePosixPath(name)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            return {"error": "This file is outside the thread workspace."}
    if not root.is_absolute() or not path.parts or ".." in path.parts:
        return {"error": "Choose a file inside the thread workspace."}

    # Pin each directory as we descend. A concurrent edit cannot redirect a
    # checked component through a symlink between validation and the read.
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        fd = os.open(str(root), flags | os.O_DIRECTORY)
        try:
            for part in path.parts[:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            file = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=fd)
        finally:
            os.close(fd)
        try:
            info = os.fstat(file)
            if not stat.S_ISREG(info.st_mode):
                return {"error": "Choose a regular text file."}
            if info.st_size > LIMIT:
                return {"error": "This file exceeds the 256 KiB preview limit."}
            with os.fdopen(file, "rb", closefd=False) as stream:
                data = stream.read(LIMIT + 1)
        finally:
            os.close(file)
    except FileNotFoundError:
        return {"error": "File not found in this workspace."}
    except OSError:
        return {"error": "Cannot open this file. Check permissions and symbolic links."}
    if len(data) > LIMIT:
        return {"error": "This file exceeds the 256 KiB preview limit."}
    try:
        if b"\x00" not in data:
            return {"path": str(path), "source": data.decode("utf-8")}
    except UnicodeDecodeError:
        pass
    return {"error": "Preview is available for UTF-8 text files."}


if __name__ == "__main__":
    print(json.dumps(read(*sys.argv[1:])))
