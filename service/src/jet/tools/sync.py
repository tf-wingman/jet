"""Synchronize only a verified session's explicit slice of the Jet library."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from ..state import Conflict, State, Target
from . import host, launch
from .library import Library, Server, Store


async def configure(state: State, target: Target, remote, thread=None):
    """Prepare only the connection that will create or run a native thread."""
    if target.provider not in ("codex", "opencode") or target.peer:
        return
    if target.provider == "opencode" and not thread:
        return
    library = Store(state).load()
    tools = library.for_session(target.session_id or target.id)
    if not tools:
        return
    result = await synchronize(library, target)
    if result["missing"]:
        raise Conflict(
            "Add credentials in Jet Tools for this session: " + ", ".join(result["missing"])
        )
    args = ([tool.model_dump() for tool in tools], result["root"], result["python"])
    if target.provider == "codex":
        remote.jet_tools = launch.codex(*args)
    else:
        remote.jet_tools = launch.opencode(*args, scope=uuid4().hex[:12], session=thread)


async def synchronize(library: Library, target: Target, *, inspect=False):
    tools = library.for_session(target.session_id or target.id)
    scripts = {
        name: Path(__file__).with_name(name).read_text()
        for name in ("gateway.py", "lane.py", "launch.py")
    }
    profile = {"provider": target.provider, "tools": [tool.model_dump() for tool in tools]}
    version = json.dumps([profile, scripts], sort_keys=True).encode()
    digest = hashlib.sha256(version).hexdigest()
    profile["digest"] = digest
    if inspect:
        result = await host.request(target, "status")
    else:
        result = await host.request(target, "sync", scripts=scripts, profile=profile)
    required = set()
    for tool in tools:
        if isinstance(tool, Server):
            required.update(tool.env.values())
            if tool.token:
                required.add(tool.token)
    return {
        **result,
        "current": result["digest"] == digest or (not result["digest"] and not tools),
        "missing": sorted(required.difference(result["credentials"])),
        "assigned": [tool.name for tool in tools],
        "launcher": f"python3 -I -S ~/.local/state/jet/tools/{target.session_id}/launch.py"
        if result["digest"]
        else None,
    }
