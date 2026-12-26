"""Synchronize only a verified session's explicit slice of the Jet library."""

import asyncio
import hashlib
import json
from pathlib import Path
from uuid import uuid4
from weakref import WeakValueDictionary

from ..state import Conflict, State, Target
from . import host, launch
from .library import Server, Store

_locks = WeakValueDictionary()


async def configure(state: State, target: Target, remote, thread=None):
    """Prepare only the connection that will create or run a native thread."""
    if target.provider not in ("codex", "opencode") or not target.direct:
        return
    if target.provider == "opencode" and not thread:
        return
    remote.jet_tools = {}
    tools, result = await prepare(Store(state), target, for_turn=True)
    if not tools:
        return
    if result["missing"]:
        raise Conflict(
            "Add credentials in Jet Tools for this session: " + ", ".join(result["missing"])
        )
    args = ([tool.model_dump() for tool in tools], result["root"], result["python"])
    if target.provider == "codex":
        remote.jet_tools = launch.codex(*args)
    else:
        remote.jet_tools = launch.opencode(*args, scope=uuid4().hex[:12], session=thread)


async def synchronize(store: Store, target: Target, *, inspect=False):
    _, result = await prepare(store, target, inspect=inspect)
    return result


def pending(store: Store):
    """Compare the current library with local receipts without opening SSH connections."""
    library = store.load()
    published = store.installed()
    changes = []
    for target in store.state.active_targets.values():
        if not target.direct or target.provider not in ("codex", "opencode"):
            continue
        tools = library.for_session(target.session_id)
        expected = render(target.provider, tools)[0]["digest"] if tools else None
        if published.get(str(target.session_id)) != expected:
            changes.append(target)
    return changes


async def prepare(store: Store, target: Target, *, inspect=False, for_turn=False):
    # Manual sync and concurrent turns must not race over one host profile.
    async with _locks.setdefault(target.session_id, asyncio.Lock()):
        for _ in range(2):
            if store.state.active_targets.get(target.id) != target:
                break
            tools = store.load().for_session(target.session_id)
            if for_turn and not tools and str(target.session_id) not in store.installed():
                return tools, None
            result = await transfer(store, target, tools, inspect)
            if (
                store.state.active_targets.get(target.id) == target
                and store.load().for_session(target.session_id) == tools
            ):
                return tools, result
        raise Conflict("Tools or the connection changed during sync. Try again.")


def render(provider, tools):
    scripts = {
        name: Path(__file__).with_name(name).read_text()
        for name in ("gateway.py", "lane.py", "launch.py")
    }
    profile = {"provider": provider, "tools": [tool.model_dump() for tool in tools]}
    version = json.dumps([profile, scripts], sort_keys=True).encode()
    profile["digest"] = hashlib.sha256(version).hexdigest()
    return profile, scripts


async def transfer(store, target, tools, inspect):
    profile, scripts = render(target.provider, tools)
    digest = profile["digest"]
    if inspect:
        result = await host.request(target, "status")
    else:
        result = await host.request(target, "sync", scripts=scripts, profile=profile)
        store.remember(target.session_id, digest if tools else None)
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
        if result["digest"] == digest
        else None,
    }
