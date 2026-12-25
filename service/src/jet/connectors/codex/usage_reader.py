"""Return just the most recent context counters from a Codex-owned rollout."""

import json
import os
import stat
import sys
from pathlib import PurePosixPath

INVALID_EVENT = (ValueError, KeyError, AttributeError, TypeError, RecursionError)


def read(path, thread):
    name = PurePosixPath(path)
    if (
        not name.is_absolute()
        or ".." in name.parts
        or not name.name.startswith("rollout-")
        or not name.name.endswith("-" + thread + ".jsonl")
    ):
        return None
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            return None
        size = 1024 * 1024
        tail = os.pread(fd, size, max(0, info.st_size - size))
    finally:
        os.close(fd)
    for line in reversed(tail.splitlines()):
        if b'"token_count"' not in line or len(line) > 32768:
            continue
        try:
            event = json.loads(line)
            payload = event["payload"]
            if event["type"] == "event_msg" and payload["type"] == "token_count":
                usage = payload["info"]
                used = usage["last_token_usage"]["total_tokens"]
                limit = usage.get("model_context_window")
                if type(used) is int:
                    return [used, limit if type(limit) is int else None]
        except INVALID_EVENT:
            continue


if __name__ == "__main__":
    print(json.dumps(read(*sys.argv[1:])))
