"""Target routing and native thread execution shared by Air Command clients."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import httpx

from . import ssh
from .codex import Codex, CodexDisconnected, CodexError
from .opencode import OpenCode, OpenCodeError
from .state import Conflict, SshSettings, State, Target

if TYPE_CHECKING:
    from .cluster import Clusters


async def host_identity(alias: str):
    result = (await ssh.command(alias, "id -un && uname -n")).strip().splitlines()
    if len(result) != 2 or not all(result):
        raise ssh.SshError("The remote account and hostname could not be verified.")
    return tuple(result)


@asynccontextmanager
async def connect(target: SshSettings):
    if target.provider == "codex":
        async with Codex.connect(target.alias) as codex:
            yield codex
    else:
        async with OpenCode.connect(target.alias, target.port, target.password()) as opencode:
            yield opencode


class Runtime:
    def __init__(self, state: State, clusters: Clusters | None = None):
        self.state = state
        self.clusters = clusters
        self.turns = {}
        self.jobs = set()

    async def probe(self, settings: SshSettings):
        account, hostname = await host_identity(settings.alias)
        async with connect(settings) as remote:
            if settings.provider == "codex":
                daemon = json.loads(
                    await ssh.command(settings.alias, "codex app-server daemon version")
                )
                account_status = await remote.call("account/read", {"refreshToken": False})
                if account_status.get("requiresOpenaiAuth") and not account_status.get("account"):
                    raise ssh.SshError("Sign in to Codex on the selected host.")
                version = daemon["appServerVersion"]
            else:
                version = remote.version
        return Target(
            **settings.model_dump(), id=uuid4(), account=account, hostname=hostname, version=version
        )

    @asynccontextmanager
    async def remote(self, target: Target):
        if (target.account, target.hostname) != await host_identity(target.alias):
            raise Conflict("This SSH alias now resolves to a different account or host.")
        async with connect(target) as remote:
            yield remote

    async def directory(self, target: Target, cursor=None, *, archived=False):
        async with self.remote(target) as remote:
            if target.provider == "codex":
                page = await remote.list_threads(cursor, archived=archived)
                next_cursor = page["nextCursor"]
            else:
                if archived:
                    return {"items": [], "next_cursor": None}
                page = await remote.list_sessions(cursor)
                next_cursor = page["cursor"]["next"]
            owned = self.clusters.owned if self.clusters else lambda *_: False
            return {
                "items": [
                    thread_summary(target, item, archived)
                    for item in page["data"]
                    if not owned(target.provider, item["id"])
                ],
                "next_cursor": next_cursor,
            }

    async def history(self, target: Target, native_id: str, cursor=None):
        async with self.remote(target) as remote:
            if target.provider == "codex":
                native = await remote.read_thread(native_id)
                page = await remote.list_turns(native_id, cursor)
                items = codex_messages(page["data"])
                next_cursor = page["nextCursor"]
            else:
                native = await remote.read_session(native_id)
                page = await remote.list_messages(native_id, cursor)
                items = opencode_messages(page["data"])
                next_cursor = page["cursor"]["next"]
        return {
            "thread": thread_summary(target, native),
            "items": items,
            "next_cursor": next_cursor,
        }

    async def create(self, target: Target, key: UUID, workspace: str, label: str, model=None):
        payload = [workspace, label, model]
        previous, fresh = self.state.reserve(target.id, key, "create", payload)
        if not fresh and (previous["state"] != "pending" or target.provider == "codex"):
            return self.recover(key, previous)
        try:
            canonical = await ssh.workspace(target.alias, workspace)
            async with self.remote(target) as remote:
                if target.provider == "codex":
                    native = await remote.create(canonical, label, model)
                else:
                    reference = (
                        dict(zip(("providerID", "modelID"), model.split("/", 1))) if model else None
                    )
                    native = await remote.create(canonical, label, key, reference)
        except (CodexError, Conflict, ValueError, OpenCodeError, ssh.SshError) as error:
            if isinstance(error, OpenCodeError) and error.status >= 500:
                return self.state.settle(key, "uncertain", message=str(error))
            return self.state.settle(key, "rejected", message=str(error))
        except CodexDisconnected, httpx.TransportError, OSError, TimeoutError, KeyError:
            return self.state.settle(
                key, "uncertain", message="The remote creation was not confirmed."
            )
        return self.state.settle(key, "completed", thread=thread_summary(target, native))

    @staticmethod
    def recover(key, record):
        if record["state"] == "pending":
            return {
                "state": "uncertain",
                "message": f"Operation {key} may have reached the remote runtime.",
            }
        return record

    async def send(self, target: Target, thread: str, key: UUID, text: str, model, effort):
        if self.clusters:
            await self.clusters.require_independent(target, thread)
        scope = (target.id, thread)
        active = self.turns.get(scope)
        if active is not None:
            if active["key"] == key and active["text"] == text:
                return {"state": active["state"], "turn_id": active.get("turn_id")}
            raise Conflict("This thread already has an unsettled turn.")
        previous, fresh = self.state.reserve(target.id, key, "send", [thread, text, model, effort])
        if not fresh:
            if previous["state"] not in ("pending", "uncertain"):
                return previous
            if target.provider == "codex":
                async with self.remote(target) as remote:
                    cursor = None
                    for _ in range(20):
                        page = await remote.list_turns(thread, cursor)
                        matches = [
                            turn
                            for turn in page["data"]
                            if any(
                                item.get("type") == "userMessage"
                                and item.get("clientId") == str(key)
                                for item in turn.get("items", ())
                            )
                        ]
                        if len(matches) == 1:
                            return self.state.settle(
                                key, matches[0]["status"], turn_id=matches[0]["id"]
                            )
                        cursor = page["nextCursor"]
                        if not cursor or matches:
                            break
                return self.recover(key, previous)
        turn = self.turns[scope] = {
            "key": key,
            "text": text,
            "state": "pending",
            "reply": "",
            "decisions": {},
        }
        run = (
            self.run_codex(target, thread, turn, model, effort)
            if target.provider == "codex"
            else self.run_opencode(target, thread, turn)
        )
        job = asyncio.create_task(run)
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)
        return {"state": "pending"}

    async def run_codex(self, target: Target, thread: str, turn, model, effort):
        key = turn["key"]
        try:
            async with self.remote(target) as remote:
                native = await remote.read_thread(thread)
                if native.get("status", {}).get("type") == "active":
                    raise Conflict("Codex already has active work on this thread.")
                await remote.resume(thread, native["cwd"])
                result = await remote.start(
                    thread, turn["text"], str(key), model=model, effort=effort
                )
                turn["turn_id"] = result["turn"]["id"]
                turn["state"] = "running"
                turn["remote"] = remote
                self.state.settle(key, "running", turn_id=turn["turn_id"])
                terminal = await follow_codex(remote, thread, turn)
                result = await remote.list_turns(thread)
                output_id = next(
                    (
                        item["id"]
                        for entry in result["data"]
                        if entry["id"] == turn["turn_id"]
                        for item in reversed(entry.get("items", []))
                        if item["type"] == "agentMessage"
                    ),
                    None,
                )
                self.state.settle(key, terminal, turn_id=turn["turn_id"], output_entry_id=output_id)
        except (CodexError, Conflict, ssh.SshError) as error:
            self.state.settle(key, "rejected", message=str(error))
        except CodexDisconnected, OSError, TimeoutError:
            self.state.settle(key, "uncertain", message="The Codex connection was interrupted.")
        finally:
            self.turns.pop((target.id, thread), None)

    async def run_opencode(self, target: Target, thread: str, turn: dict):
        key = turn["key"]
        try:
            async with self.remote(target) as remote:
                await remote.read_session(thread)
                result = await remote.prompt(thread, turn["text"], key)
                message_id = result["id"]
                turn.update(state="queued", turn_id=message_id, remote=remote)
                self.state.settle(key, "queued", message_id=message_id)
                async with asyncio.timeout(3600):
                    while True:
                        page = await remote.list_messages(thread)
                        messages = page["data"]
                        prompt_index = next(
                            (
                                index
                                for index, item in enumerate(messages)
                                if item["id"] == message_id
                            ),
                            None,
                        )
                        is_active = await remote.active(thread)
                        if is_active and turn["state"] == "queued":
                            turn["state"] = "running"
                            self.state.settle(key, "running", message_id=message_id)
                        if prompt_index is not None and not is_active:
                            newer = []
                            for item in reversed(messages[:prompt_index]):
                                if item.get("type") == "user":
                                    break
                                newer.append(item)
                            output_id = next(
                                (
                                    item["id"]
                                    for item in reversed(newer)
                                    if item["type"] == "assistant"
                                ),
                                None,
                            )
                            if output_id or any(item["type"] == "idle" for item in newer):
                                self.state.settle(
                                    key,
                                    "completed" if output_id else "failed",
                                    message_id=message_id,
                                    output_entry_id=output_id,
                                )
                                break
                        await asyncio.sleep(1.5)
        except (OpenCodeError, ssh.SshError) as error:
            state = (
                "rejected"
                if not isinstance(error, OpenCodeError) or error.status < 500
                else "uncertain"
            )
            self.state.settle(key, state, message=str(error))
        except httpx.TransportError, OSError, TimeoutError, KeyError:
            self.state.settle(
                key, "uncertain", message="OpenCode did not confirm the turn outcome."
            )
        finally:
            self.turns.pop((target.id, thread), None)


async def follow_codex(remote: Codex, native_id: str, turn: dict):
    while True:
        if remote.closed.is_set() and remote.notifications.empty():
            raise CodexDisconnected("The Codex connection closed during a turn.")
        try:
            async with asyncio.timeout(2):
                frame = await remote.notifications.get()
        except TimeoutError:
            continue
        params = frame.get("params", {})
        if params.get("threadId") != native_id:
            continue
        method = frame.get("method")
        owner = params.get("turnId") or params.get("turn", {}).get("id")
        if owner != turn["turn_id"] and method != "serverRequest/resolved":
            continue
        if method == "item/agentMessage/delta":
            turn["reply"] = (turn["reply"] + params["delta"])[-131072:]
        elif method == "turn/completed":
            return params["turn"]["status"]
        elif method == "serverRequest/resolved":
            turn["decisions"].pop(str(params["requestId"]), None)
        elif "id" in frame:
            turn["decisions"][str(frame["id"])] = frame


def thread_summary(target: Target, native: dict, archived=False):
    if target.provider == "codex":
        title = native.get("name") or native.get("preview")
        workspace = native["cwd"]
        updated = native.get("updatedAt")
        activity = native.get("status", {}).get("type")
    else:
        title = native.get("title")
        workspace = native["location"]["directory"]
        updated = native.get("time", {}).get("updated", 0) / 1000
        activity = None
    return {
        "target": str(target.id),
        "id": native["id"],
        "title": title or "New thread",
        "workspace": workspace,
        "updated": updated,
        "activity": activity,
        "archived": archived,
    }


def codex_messages(turns):
    items = []
    for turn in reversed(turns):
        for item in turn.get("items", ()):
            if item["type"] == "userMessage":
                text = "\n".join(
                    part["text"] for part in item["content"] if part.get("type") == "text"
                )
                role = "user"
            elif item["type"] in ("agentMessage", "plan"):
                text = item.get("text", "")
                role = "assistant"
            else:
                continue
            items.append({"id": item["id"], "role": role, "text": text})
    return items


def opencode_messages(messages):
    items = []
    for item in reversed(messages):
        created = item.get("time", {}).get("created")
        at = (
            datetime.fromtimestamp(created / 1000, UTC).isoformat() if created is not None else None
        )
        if item.get("type") == "user":
            text = item.get("text") or item.get("content", {}).get("text", "")
            items.append({"id": item["id"], "role": "user", "text": text, "at": at})
        elif item.get("type") == "assistant":
            parts = item.get("content", [])
            text = "\n".join(part.get("text", "") for part in parts if part.get("type") == "text")
            items.append({"id": item["id"], "role": "assistant", "text": text, "at": at})
    return items
