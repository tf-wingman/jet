import asyncio
import json
import math
from contextlib import suppress
from datetime import UTC, datetime
from uuid import uuid5

import httpx

from ...state import Conflict
from ...work import command, excerpt, files, status
from ..base import SshConnector, selected_choice, summary
from .client import OpenCode, OpenCodeError, model_reference


def thread_summary(native):
    return summary(
        native["id"],
        native.get("title"),
        native["location"]["directory"],
        native.get("time", {}).get("updated", 0) / 1000,
    )


class OpenCodeConnector(SshConnector[OpenCode]):
    id = "opencode"
    name = "OpenCode"
    start_command = "opencode service start"
    default_port = 49374
    password_required = True
    retry_create = True

    def connect(self, settings):
        return OpenCode.connect(settings.alias, settings.port, settings.password())

    async def probe(self, remote):
        return remote.version

    async def directory(self, remote, cursor, archived):
        page = await remote.list_sessions(cursor)
        return [thread_summary(row) for row in page["data"]], page["cursor"]["next"]

    async def read(self, remote, thread):
        return thread_summary(await remote.read_session(thread))

    async def history(self, remote, thread, cursor, attach_work):
        page = await remote.list_messages(thread, cursor)
        return opencode_messages(page["data"], attach_work), page["cursor"]["next"]

    async def manage(self, remote, thread, changes):
        native = await remote.read_session(thread)
        if await remote.active(thread):
            raise Conflict("Wait for this turn to finish before changing the thread.")
        if "title" in changes:
            native = await remote.rename(thread, changes["title"])
        if changes.get("model"):
            await remote.switch_model(thread, changes["model"])

        return thread_summary(native)

    async def models(self, remote, settings, workspace):
        canonical = await self.workspace(settings, workspace) if workspace else None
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

    async def create(self, remote, workspace, title, key, model):
        reference = model_reference(model) if model else None
        return thread_summary(await remote.create(workspace, title, key, reference))

    async def answer(self, remote, thread, turn_id, decision, choice):
        kind = decision.get("kind", "permission")
        response = (
            {"answer": form_answer(choice)} if kind == "form" else selected_choice(decision, choice)
        )
        page = await remote.list_messages(thread)
        if current_open_prompt(page["data"]) != turn_id:
            return False
        await remote.answer(thread, kind, decision["native_id"], response)
        return True

    async def run(self, remote, thread, turn, model, effort, stage, record):
        key = turn["key"]
        events = None
        try:
            await remote.read_session(thread)
            if model and not await remote.active(thread):
                await remote.switch_model(thread, model)
            attachments = await stage()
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
            record("queued", message_id=message_id)
            async with asyncio.timeout(3600):
                while True:
                    page = await remote.list_messages(thread)
                    messages = page["data"]
                    is_active = await remote.active(thread)
                    owned_execution = is_active and current_open_prompt(messages) == message_id
                    if owned_execution and turn["state"] == "queued":
                        turn["state"] = "running"
                        record("running", message_id=message_id)
                    if owned_execution:
                        turn["decisions"] = await opencode_decisions(
                            remote, thread, key, turn["decisions"]
                        )
                    else:
                        turn["decisions"] = {}
                    if resolved := open_turn_result(messages, message_id):
                        status, references = resolved
                        record(status, **references)
                        break
                    await asyncio.sleep(1.5)
        finally:
            if events is not None:
                events.cancel()
                await asyncio.gather(events, return_exceptions=True)

    async def find_turn(self, remote, thread, key):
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
            attach_work(entry, opencode_work(parts))
            if text or entry.get("work"):
                items.append(entry)
    return items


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
