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


def codex_work(parts):
    for part in parts:
        state = status(part.get("status"))
        if part["type"] == "commandExecution":
            yield command(
                part, state, part.get("command"), part.get("exitCode"), part.get("aggregatedOutput")
            )
        elif part["type"] == "fileChange":
            yield files(
                part,
                state,
                [
                    {
                        "path": change["path"],
                        "change": {"add": "created", "delete": "deleted", "update": "modified"}.get(
                            change.get("kind", {}).get("type")
                        ),
                        "diff": excerpt(change.get("diff")),
                    }
                    for change in part.get("changes", [])
                    if change.get("path")
                ],
            )


def opencode_work(parts):
    for part in parts:
        if part.get("type") != "tool" or not part.get("id"):
            continue
        tool = part.get("name")
        details = part.get("state", {})
        state = status(details.get("status"))
        parameters = details.get("input") or {}
        metadata = details.get("metadata") or {}
        if tool in ("bash", "shell", "terminal"):
            output = details.get("error") or "\n".join(
                item.get("text", "")
                for item in details.get("content", [])
                if item.get("type") == "text"
            )
            yield command(part, state, parameters.get("command"), metadata.get("exit"), output)
        elif tool in ("edit", "write", "apply_patch", "read"):
            path = parameters.get("path") or parameters.get("filePath")
            if isinstance(path, str) and path:
                diff = excerpt(metadata.get("diff"))
                change = "modified" if (tool == "edit" or diff) else None
                yield files(part, state, [{"path": path, "change": change, "diff": diff}])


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
