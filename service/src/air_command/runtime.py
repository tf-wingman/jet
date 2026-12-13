"""Target routing and native thread execution shared by Air Command clients."""

import asyncio
import json
import math
from collections import OrderedDict
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4, uuid5
from weakref import WeakValueDictionary

import httpx

from . import ssh, work
from .attachments import Files
from .codex import Codex, CodexDisconnected, CodexError
from .opencode import OpenCode, OpenCodeError, model_reference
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
        self.files = Files(state.journal_file.parent)
        self.clusters = clusters
        self.turns = {}
        self.jobs = set()
        self.settings_locks = WeakValueDictionary()
        self.work_reports = OrderedDict()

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
                page = await remote.list_sessions(cursor)
                next_cursor = page["cursor"]["next"]
            owned = self.clusters.owned if self.clusters else lambda *_: False
            items = []
            for item in page["data"]:
                if owned(target, item["id"]):
                    continue
                chosen = self.state.settings(target.id, item["id"])
                hidden = chosen.get("archived", False)
                if target.provider == "opencode" and hidden != archived:
                    continue
                items.append({**thread_summary(target, item, archived), **chosen})
            return {
                "items": items,
                "next_cursor": next_cursor,
            }

    async def history(self, target: Target, native_id: str, cursor=None):
        def attach_work(entry, parts):
            evidence = work.report(target.id, native_id, entry["id"], parts)
            if evidence:
                entry["work"], detail = evidence
                scope = (target.id, native_id, detail["request_id"])
                self.work_reports[scope] = detail
                self.work_reports.move_to_end(scope)
                if len(self.work_reports) > 64:
                    self.work_reports.popitem(last=False)

        async with self.remote(target) as remote:
            if target.provider == "codex":
                native = await remote.read_thread(native_id)
                page = await remote.list_turns(native_id, cursor)
                items = codex_messages(page["data"], attach_work)
                next_cursor = page["nextCursor"]
            else:
                native = await remote.read_session(native_id)
                page = await remote.list_messages(native_id, cursor)
                items = opencode_messages(page["data"], attach_work)
                next_cursor = page["cursor"]["next"]
        return {
            "thread": {
                **thread_summary(target, native),
                **self.state.settings(target.id, native_id),
            },
            "items": items,
            "next_cursor": next_cursor,
        }

    async def work_report(self, target: Target, thread: str, request: UUID):
        scope = (target.id, thread, str(request))
        cursor = None
        for _ in range(12):
            if scope in self.work_reports:
                self.work_reports.move_to_end(scope)
                return self.work_reports[scope]
            cursor = (await self.history(target, thread, cursor))["next_cursor"]
            if not cursor:
                return self.work_reports.get(scope)
        return self.work_reports.get(scope)

    async def manage(self, target: Target, thread: str, changes: dict, revision: int):
        lock = self.settings_locks.setdefault((target.id, thread), asyncio.Lock())
        async with lock:
            return await self.apply_settings(target, thread, changes, revision)

    async def apply_settings(self, target: Target, thread: str, changes: dict, revision: int):
        if self.clusters:
            await self.clusters.require_independent(target, thread)
        if self.active_turn(target, thread):
            raise Conflict("Wait for this turn to finish before changing the thread.")
        current = self.state.settings(target.id, thread)
        if current.get("revision", 0) != revision:
            raise Conflict("Refresh the thread before changing settings from an older view.")
        async with self.remote(target) as remote:
            if target.provider == "codex":
                native = await remote.read_thread(thread)
                if native.get("status", {}).get("type") == "active":
                    raise Conflict("Wait for this turn to finish before changing the thread.")
                if "title" in changes:
                    await remote.rename(thread, changes["title"])
                    native["name"] = changes["title"]
                if "archived" in changes:
                    method = "thread/archive" if changes["archived"] else "thread/unarchive"
                    await remote.call(method, {"threadId": thread})
            else:
                native = await remote.read_session(thread)
                if await remote.active(thread):
                    raise Conflict("Wait for this turn to finish before changing the thread.")
                if "title" in changes:
                    native = await remote.rename(thread, changes["title"])
                if changes.get("model"):
                    await remote.switch_model(thread, changes["model"])
        preferences = self.state.change_settings(target.id, thread, changes)
        return {**thread_summary(target, native), **preferences}

    async def models(self, target: Target, workspace: str | None = None):
        async with self.remote(target) as remote:
            if target.provider == "codex":
                cursor = None
                models = []
                while True:
                    page = await remote.call("model/list", {"cursor": cursor, "limit": 100})
                    models.extend(
                        {
                            "id": item["model"],
                            "label": item.get("displayName") or item["model"],
                            "efforts": [
                                effort["reasoningEffort"]
                                for effort in item.get("supportedReasoningEfforts", [])
                            ],
                        }
                        for item in page["data"]
                    )
                    cursor = page.get("nextCursor")
                    if not cursor:
                        return models
            canonical = await ssh.workspace(target.alias, workspace) if workspace else None
            items = await remote.list_models(canonical)
            return [
                {
                    "id": f"{item['providerID']}/{item['modelID']}",
                    "label": f"{item['name']} · {item['providerID']}",
                    "efforts": [],
                }
                for item in items
                if item.get("enabled")
            ]

    async def create(
        self, target: Target, key: UUID, workspace: str, label: str, model=None, effort=None
    ):
        payload = [workspace, label, model, effort]
        previous, fresh = self.state.reserve(target.id, key, "create", payload)
        if not fresh and (
            previous["state"] not in ("pending", "uncertain") or target.provider == "codex"
        ):
            return self.recover(key, previous)
        try:
            canonical = await ssh.workspace(target.alias, workspace)
            async with self.remote(target) as remote:
                if target.provider == "codex":
                    native = await remote.create(canonical, label, model)
                else:
                    reference = model_reference(model) if model else None
                    native = await remote.create(canonical, label, key, reference)
        except (CodexError, Conflict, ValueError, OpenCodeError, ssh.SshError) as error:
            if isinstance(error, OpenCodeError) and error.status >= 500:
                return self.state.settle(key, "uncertain", message=str(error))
            return self.state.settle(key, "rejected", message=str(error))
        except CodexDisconnected, httpx.TransportError, OSError, TimeoutError, KeyError:
            return self.state.settle(
                key, "uncertain", message="The remote creation was not confirmed."
            )
        if model or effort:
            self.state.change_settings(target.id, native["id"], {"model": model, "effort": effort})
        return self.state.settle(key, "completed", thread=thread_summary(target, native))

    @staticmethod
    def recover(key, record):
        if record["state"] == "pending":
            return {
                "state": "uncertain",
                "message": f"Operation {key} may have reached the remote runtime.",
            }
        return record

    async def send(
        self, target: Target, thread: str, key: UUID, text: str, model, effort, attachments=()
    ):
        if not text.strip() and not attachments:
            raise ValueError("Enter a message or attach a file.")
        if self.clusters:
            await self.clusters.require_independent(target, thread)
        settings = self.state.settings(target.id, thread)
        model = model or settings.get("model")
        effort = effort or settings.get("effort")
        payload = [thread, text, model, effort]
        if attachments:
            payload.append([attachment.model_dump() for attachment in attachments])
        scope = (target.id, thread)
        active = self.turns.get(scope)
        if active is not None:
            if active["key"] == key and active["text"] == text:
                self.state.reserve(target.id, key, "send", payload)
                return {"state": active["state"], "turn_id": active.get("turn_id")}
            raise Conflict("This thread already has an unsettled turn.")
        previous, fresh = self.state.reserve(target.id, key, "send", payload)
        if not fresh:
            return await self.reconcile(key, previous)
        try:
            inputs = self.files.bind(target, thread, attachments)
        except ValueError as error:
            return self.state.settle(key, "rejected", message=str(error))
        turn = self.turns[scope] = {
            "key": key,
            "text": text,
            "state": "pending",
            "reply": "",
            "decisions": {},
        }
        run = (
            self.run_codex(target, thread, turn, model, effort, inputs)
            if target.provider == "codex"
            else self.run_opencode(target, thread, turn, model, inputs)
        )
        job = asyncio.create_task(run)
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)
        return {"state": "pending"}

    async def reconcile(self, key: UUID, record: dict):
        if record.get("operation") != "send":
            return record
        if record["state"] not in (
            "pending",
            "queued",
            "running",
            "inProgress",
            "uncertain",
        ):
            target = self.state.targets.get(UUID(record["target_id"]))
            if target:
                await self.release_inputs(target, key)
            return self.state.commands[str(key)]
        target = self.state.targets.get(UUID(record["target_id"]))
        thread = record["thread_id"]
        if target is None:
            return self.state.settle(
                key, "uncertain", message="Reconnect the original target to check this turn."
            )
        if self.active_turn(target, thread):
            return record
        try:
            async with self.remote(target) as remote:
                if target.provider == "codex":
                    outcome = await self.find_codex_turn(remote, thread, key)
                else:
                    outcome = await self.find_opencode_turn(remote, thread, key)
        except (
            ssh.SshError,
            CodexDisconnected,
            CodexError,
            OpenCodeError,
            httpx.TransportError,
            OSError,
            TimeoutError,
        ):
            outcome = None
        if outcome is None:
            return self.state.settle(
                key,
                "uncertain",
                message="The remote history does not confirm the original submission.",
            )
        status, references = outcome
        self.state.settle(key, status, message=None, **references)
        await self.release_inputs(target, key)
        return self.state.commands[str(key)]

    async def stage_inputs(self, target, key, inputs):
        files = await self.files.remote(target, inputs)
        if files:
            self.state.settle(key, "pending", attachment_directory=str(files[0][0].parent))
        return files

    async def release_inputs(self, target, key):
        record = self.state.commands[str(key)]
        path = record.get("attachment_directory")
        if not path or record["state"] not in ("completed", "failed", "interrupted", "rejected"):
            return
        try:
            if not await self.files.remove_remote(target, path):
                return
        except ssh.SshError, OSError:
            return
        record = self.state.commands[str(key)]
        self.state.settle(key, record["state"], attachment_directory=None)

    @staticmethod
    async def find_codex_turn(remote, thread, key):
        matches = {}
        cursor = None
        for _ in range(20):
            page = await remote.list_turns(thread, cursor)
            for turn in page["data"]:
                if any(
                    item.get("type") == "userMessage" and item.get("clientId") == str(key)
                    for item in turn.get("items", ())
                ):
                    matches[turn["id"]] = turn
            cursor = page["nextCursor"]
            if not cursor or len(matches) > 1:
                break
        if len(matches) != 1 or cursor:
            return None
        result = next(iter(matches.values()))
        status = "running" if result["status"] == "inProgress" else result["status"]
        return status, {
            "turn_id": result["id"],
            "output_entry_id": next(
                (
                    item["id"]
                    for item in reversed(result.get("items", ()))
                    if item.get("type") == "agentMessage"
                ),
                None,
            ),
        }

    @staticmethod
    async def find_opencode_turn(remote, thread, key):
        message_id = "msg_" + key.hex
        if any(item["id"] == message_id for item in await remote.inbox(thread)):
            return "queued", {"message_id": message_id}
        cursor = None
        messages = []
        for _ in range(20):
            page = await remote.list_messages(thread, cursor)
            messages.extend(page["data"])
            if any(item["id"] == message_id for item in page["data"]):
                found = open_turn_result(messages, message_id)
                if found is not None:
                    return found
                if current_open_prompt(messages) == message_id and await remote.active(thread):
                    return "running", {"message_id": message_id}
                break
            cursor = page["cursor"]["next"]
            if not cursor:
                break
        return None

    async def run_codex(self, target: Target, thread: str, turn, model, effort, inputs):
        key = turn["key"]
        try:
            async with self.remote(target) as remote:
                native = await remote.read_thread(thread)
                if native.get("status", {}).get("type") == "active":
                    raise Conflict("Codex already has active work on this thread.")
                attachments = await self.stage_inputs(target, key, inputs)
                await remote.resume(thread, native["cwd"])
                result = await remote.start(
                    thread,
                    turn["text"],
                    str(key),
                    model=model,
                    effort=effort,
                    attachments=attachments,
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
            self.state.settle(
                key, "uncertain" if turn.get("turn_id") else "rejected", message=str(error)
            )
        except CodexDisconnected, OSError, TimeoutError, KeyError, TypeError, ValueError:
            self.state.settle(key, "uncertain", message="The Codex connection was interrupted.")
        finally:
            self.turns.pop((target.id, thread), None)
            await self.release_inputs(target, key)

    def active_turn(self, target: Target, thread: str):
        return self.turns.get((target.id, thread))

    async def control(
        self,
        target: Target,
        thread: str,
        turn_id: str,
        key: UUID,
        action: str,
        *,
        text: str | None = None,
        request_id: str | None = None,
        choice: str | None = None,
    ):
        if self.clusters:
            await self.clusters.require_independent(target, thread)
        previous, fresh = self.state.reserve(
            target.id, key, action, [thread, turn_id, text, request_id, choice]
        )
        if not fresh:
            return self.recover(key, previous)
        active = self.active_turn(target, thread)
        if not active or active.get("turn_id") != turn_id:
            return self.state.settle(key, "target_finished")
        remote = active.get("remote")
        decision = None
        try:
            if action == "answer":
                decision = active["decisions"].get(request_id)
                if not decision or decision.get("submitting"):
                    return self.state.settle(key, "target_finished")
                kind = decision.get("kind", "permission")
                if kind == "form":
                    try:
                        response = {"answer": form_answer(choice)}
                    except ValueError as error:
                        return self.state.settle(key, "rejected", message=str(error))
                elif choice in {item["id"] for item in decision["prompt"]["choices"]}:
                    response = {"decision": choice}
                else:
                    return self.state.settle(key, "rejected", message="Choose an offered response.")
                decision["submitting"] = True
                if target.provider == "codex":
                    await remote.send({"id": decision["native_id"], "result": response})
                else:
                    page = await remote.list_messages(thread)
                    if current_open_prompt(page["data"]) != turn_id:
                        active["decisions"].pop(request_id, None)
                        return self.state.settle(key, "target_finished")
                    await remote.answer(thread, kind, decision["native_id"], response)
                active["decisions"].pop(request_id, None)
            elif target.provider != "codex":
                return self.state.settle(key, "unsupported")
            elif action == "interrupt":
                await remote.interrupt(thread, turn_id)
            elif action == "steer" and text and text.strip():
                await remote.steer(thread, turn_id, text, str(key))
            else:
                return self.state.settle(key, "unsupported")
        except (CodexError, OpenCodeError) as error:
            if decision is not None:
                decision["submitting"] = False
            return self.state.settle(key, "rejected", message=str(error))
        except CodexDisconnected, httpx.TransportError, OSError, TimeoutError:
            return self.state.settle(
                key, "uncertain", message="The remote control outcome is unknown."
            )
        return self.state.settle(key, "delivered")

    async def run_opencode(self, target: Target, thread: str, turn: dict, model, inputs):
        key = turn["key"]
        events = None
        try:
            async with self.remote(target) as remote:
                await remote.read_session(thread)
                if model and not await remote.active(thread):
                    await remote.switch_model(thread, model)
                attachments = await self.stage_inputs(target, key, inputs)
                ready = asyncio.Event()
                events = asyncio.create_task(
                    follow_opencode(remote, thread, "msg_" + key.hex, turn, ready)
                )
                with suppress(TimeoutError):
                    async with asyncio.timeout(3):
                        await ready.wait()
                result = await remote.prompt(thread, turn["text"], key, attachments=attachments)
                message_id = result["id"]
                turn.update(state="queued", turn_id=message_id, remote=remote)
                self.state.settle(key, "queued", message_id=message_id)
                async with asyncio.timeout(3600):
                    while True:
                        page = await remote.list_messages(thread)
                        messages = page["data"]
                        is_active = await remote.active(thread)
                        owned_execution = is_active and current_open_prompt(messages) == message_id
                        if owned_execution and turn["state"] == "queued":
                            turn["state"] = "running"
                            self.state.settle(key, "running", message_id=message_id)
                        if owned_execution:
                            turn["decisions"] = await opencode_decisions(
                                remote, thread, key, turn["decisions"]
                            )
                        else:
                            turn["decisions"] = {}
                        if resolved := open_turn_result(messages, message_id):
                            status, references = resolved
                            self.state.settle(key, status, **references)
                            break
                        await asyncio.sleep(1.5)
        except (OpenCodeError, ssh.SshError) as error:
            accepted = (
                turn.get("turn_id") or isinstance(error, OpenCodeError) and error.status >= 500
            )
            state = "uncertain" if accepted else "rejected"
            self.state.settle(key, state, message=str(error))
        except httpx.TransportError, OSError, TimeoutError, KeyError, TypeError, ValueError:
            self.state.settle(
                key, "uncertain", message="OpenCode did not confirm the turn outcome."
            )
        finally:
            if events is not None:
                events.cancel()
                await asyncio.gather(events, return_exceptions=True)
            self.turns.pop((target.id, thread), None)
            await self.release_inputs(target, key)


def form_answer(choice):
    try:
        answer = json.loads(choice if isinstance(choice, str) else "")
    except ValueError as error:
        raise ValueError("Enter the OpenCode form response as a JSON object.") from error
    if not isinstance(answer, dict) or any(
        (type(value) is float and not math.isfinite(value))
        or (
            type(value) not in (str, int, float, bool)
            and (not isinstance(value, list) or any(not isinstance(item, str) for item in value))
        )
        for value in answer.values()
    ):
        raise ValueError("Form values must be text, numbers, booleans, or lists of text.")
    return answer


async def opencode_decisions(remote, thread, key, previous):
    decisions = {}
    for kind in ("permission", "form"):
        for request in await remote.decisions(thread, kind):
            if request.get("sessionID", thread) != thread:
                continue
            native_id = request["id"]
            decision_id = str(uuid5(key, native_id))
            if decision_id in previous:
                decisions[decision_id] = previous[decision_id]
                continue
            if kind == "permission":
                prompt = {
                    "title": request.get("permission", "Permission"),
                    "detail": "\n".join(request.get("patterns", ())),
                    "choices": [
                        {"id": "once", "label": "Approve once"},
                        {"id": "reject", "label": "Reject"},
                    ],
                }
            else:
                fields = [
                    f"{field['key']} ({field['type']})"
                    + (" · required" if field.get("required") else "")
                    + (
                        " · " + ", ".join(str(option["value"]) for option in field["options"])
                        if field.get("options")
                        else ""
                    )
                    for field in request.get("fields", ())
                    if not field.get("hidden") and field.get("type") != "external"
                ]
                prompt = {
                    "title": request.get("title", "OpenCode form"),
                    "detail": "\n".join(["Submit a JSON object using these field names.", *fields]),
                    "choices": [],
                    "allow_text": True,
                }
            decisions[decision_id] = {
                "id": decision_id,
                "native_id": native_id,
                "kind": kind,
                "prompt": prompt,
            }
    return decisions


def current_open_prompt(messages):
    """Find the newest executed prompt that has no durable terminal result."""
    for message in messages:
        if message["type"] == "idle":
            return None
        if message["type"] == "user":
            return message["id"]
    return None


def open_turn_result(messages, message_id):
    prompt_index = next(
        (index for index, item in enumerate(messages) if item["id"] == message_id), None
    )
    if prompt_index is None:
        return None
    result = []
    for item in reversed(messages[:prompt_index]):
        if item.get("type") == "user":
            break
        result.append(item)
    completion = next((item for item in result if item["type"] == "idle"), None)
    if completion is None:
        return None
    final = next((item["id"] for item in reversed(result) if item["type"] == "assistant"), None)
    return (
        {"succeeded": "completed", "interrupted": "interrupted"}.get(
            completion["outcome"], "failed"
        ),
        {"message_id": message_id, "output_entry_id": final},
    )


async def follow_opencode(remote: OpenCode, thread: str, message_id: str, turn: dict, ready):
    """Read live deltas only after OpenCode delivers this exact inbox item."""
    delivered = False
    try:
        async for event in remote.events():
            kind, data = event.get("type"), event.get("data", {})
            if kind == "server.connected":
                ready.set()
                continue
            if data.get("sessionID") != thread:
                continue
            if kind == "session.inbox.delivered":
                if delivered and data.get("inboxID") != message_id:
                    break
                delivered = data.get("inboxID") == message_id
            if not delivered:
                continue
            if kind == "session.text.delta":
                turn["reply"] = (turn["reply"] + data.get("delta", ""))[-131072:]
            elif kind in (
                "session.execution.succeeded",
                "session.execution.failed",
                "session.execution.interrupted",
            ):
                break
    except httpx.TransportError, OpenCodeError, ValueError:
        # The durable message window determines the result even when live events are lost.
        pass
    finally:
        ready.set()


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
            decision_id = str(uuid5(turn["key"], str(params["requestId"])))
            turn["decisions"].pop(decision_id, None)
        elif "id" in frame and method in (
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
        ):
            decision_id = str(uuid5(turn["key"], str(frame["id"])))
            options = {
                "accept": "Approve once",
                "acceptForSession": "Approve for session",
                "decline": "Decline",
                "cancel": "Cancel",
            }
            supported = params.get("availableDecisions") or options
            choices = [
                {"id": name, "label": options[name]}
                for name in supported
                if isinstance(name, str) and name in options
            ]
            if choices:
                turn["decisions"][decision_id] = {
                    "id": decision_id,
                    "native_id": frame["id"],
                    "prompt": {
                        "title": "Codex approval",
                        "detail": params.get("command")
                        or params.get("reason")
                        or "Review the proposed change.",
                        "choices": choices,
                    },
                }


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


def codex_messages(turns, attach_work):
    items = []
    for turn in reversed(turns):
        turn_items = turn.get("items", ())
        reply = None
        for item in turn_items:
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
            entry = {"id": item["id"], "role": role, "text": text}
            items.append(entry)
            if role == "assistant":
                reply = entry
        if reply is None:
            evidence = {"id": "work-" + turn["id"], "role": "assistant", "text": ""}
            attach_work(evidence, work.codex_work(turn_items))
            if evidence.get("work"):
                items.append(evidence)
        else:
            attach_work(reply, work.codex_work(turn_items))
    return items


def opencode_messages(messages, attach_work):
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
            entry = {"id": item["id"], "role": "assistant", "text": text, "at": at}
            attach_work(entry, work.opencode_work(parts))
            if text or entry.get("work"):
                items.append(entry)
    return items
