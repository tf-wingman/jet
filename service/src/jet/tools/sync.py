"""Synchronize only a verified session's explicit slice of the Jet library."""

import hashlib
import json
from pathlib import Path

from ..state import Target
from . import host
from .library import Library, Server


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
