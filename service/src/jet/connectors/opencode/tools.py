"""OpenCode v2 runtime MCP registrations live at directory scope until removed."""

import asyncio
import logging
from contextlib import asynccontextmanager

import httpx

from ...state import Conflict
from .client import OpenCode, OpenCodeError

logger = logging.getLogger(__name__)


async def ready(remote, params, servers):
    try:
        async with asyncio.timeout(20):
            while True:
                result = await remote.request("GET", "/api/mcp", params=params)
                statuses = {item["name"]: item["status"]["status"] for item in result["data"]}
                if all(statuses.get(name) == "connected" for name in servers):
                    return
                if any(statuses.get(name) in ("failed", "needs_auth") for name in servers):
                    raise Conflict("OpenCode could not connect a Jet MCP server. Check Tools.")
                await asyncio.sleep(0.2)
    except TimeoutError as error:
        raise Conflict("OpenCode is still connecting Jet tools. Retry the turn.") from error


@asynccontextmanager
async def registered(remote: OpenCode, thread: str, overlay: dict):
    if not overlay:
        yield
        return
    session = await remote.read_session(thread)
    if await remote.active(thread):
        # An existing native turn owns its configuration and approvals.
        yield
        return
    params = {"location[directory]": session["location"]["directory"]}
    path = remote.session_path(thread)
    previous = session.get("permissions") or []
    temporary = overlay["permissions"]
    applied = [*previous, *temporary]
    servers = overlay["mcp"]["servers"]
    paths = []
    try:
        await remote.request("PATCH", path, json={"permissions": applied})
        for name, config in servers.items():
            paths.append("/api/experimental/mcp/" + name)
            await remote.request("PUT", paths[-1], params=params, json={"config": config})
        await ready(remote, params, servers)
        yield
    finally:
        # Keep concurrent permission edits. A cleanup failure cannot un-send a prompt.
        for url in reversed(paths):
            try:
                await remote.request("DELETE", url, params=params)
            except OpenCodeError, httpx.HTTPError:
                logger.warning("OpenCode did not confirm removal of a Jet MCP registration.")
        try:
            latest = await remote.read_session(thread)
            current = latest.get("permissions") or []
            # Native approval decisions may add rules during this turn. Remove
            # only the intact block that contains this turn's unique MCP names.
            for i in range(len(current) - len(temporary) + 1):
                end = i + len(temporary)
                if current[i:end] == temporary:
                    restored = current[:i] + current[end:]
                    await remote.request("PATCH", path, json={"permissions": restored})
                    break
        except OpenCodeError, httpx.HTTPError:
            logger.warning("OpenCode did not confirm removal of Jet tool permissions.")
