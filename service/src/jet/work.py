"""Translate recorded provider work into bounded excerpts for the clients."""

from uuid import uuid5

MAX_ITEMS = 30
MAX_FILES = 12
EXCERPT = 8192


def excerpt(value):
    return value[:EXCERPT] if isinstance(value, str) and value else None


def status(value):
    return {
        "completed": "completed",
        "failed": "failed",
        "error": "failed",
        "declined": "declined",
        "interrupted": "interrupted",
        "inProgress": "running",
        "running": "running",
        "pending": "pending",
    }.get(value, "unknown")


def command(part, state, command_text, exit_code, output):
    code = exit_code if type(exit_code) is int and -(2**31) <= exit_code < 2**31 else None
    return {
        "id": part["id"],
        "kind": "command",
        "state": "failed" if code and state == "completed" else state,
        "command": excerpt(command_text),
        "exit_code": code,
        "output": excerpt(output),
        "files": [],
        "omitted_files": 0,
    }


def files(part, state, changes):
    return {
        "id": part["id"],
        "kind": "files",
        "state": state,
        "files": changes[:MAX_FILES],
        "omitted_files": max(0, len(changes) - MAX_FILES),
        "command": None,
        "exit_code": None,
        "output": None,
    }


def report(target, thread, entry, work):
    items = []
    omitted = 0
    for item in work:
        if len(items) < MAX_ITEMS:
            items.append(item)
        else:
            omitted += 1
    if not items:
        return None
    request_id = str(uuid5(uuid5(target, thread), entry))
    paths = list(
        dict.fromkeys(file["path"] for item in items for file in item["files"] if file["change"])
    )
    summary = {
        "request_id": request_id,
        "files_changed": len(paths),
        "file_operations": sum(item["kind"] == "files" for item in items),
        "commands": sum(item["kind"] == "command" for item in items),
        "failed": sum(item["state"] == "failed" for item in items),
        "omitted": omitted,
        "current": None,
        "paths": paths[:MAX_FILES],
    }
    return summary, {"request_id": request_id, "items": items}
