"""Adapt local session records to the desktop and terminal reader's shared wire contract."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import ssh
from .attachments import Attachment
from .connectors import descriptions
from .connectors.base import ConnectorError, Disconnected
from .state import Conflict


def now():
    return datetime.now(UTC).isoformat()


def page(items, cursor=None):
    return {"items": items, "next_cursor": cursor, "as_of": now(), "snapshot": "local"}


def native_instance(key, target, thread, reachability="reachable"):
    active = reachability == "reachable" and thread.get("activity") == "active"
    return {
        "id": key,
        "label": thread["title"],
        "target": {"id": str(target.id), "label": target.label},
        "workspace": thread["workspace"],
        "tool_name": target.connector.name,
        "model": thread.get("model") or "",
        "effort": thread.get("effort") or "",
        "status": "ended" if thread.get("archived") else "running" if active else "idle",
        "reachability": reachability,
    }


class NewThread(BaseModel):
    target_id: UUID
    label: str = Field(min_length=1, max_length=200)
    workspace: str = Field(min_length=1, max_length=4096)
    model: str | None = None
    effort: str | None = None


class NewTurn(BaseModel):
    text: str = Field(max_length=131072)
    attachments: list[Attachment] = Field(default_factory=list, max_length=32)


class ThreadCommand(BaseModel):
    key: UUID
    name: Literal["btw", "fork", "compact"]
    text: str = Field(default="", max_length=131072)


class Control(BaseModel):
    text: str | None = Field(default=None, max_length=131072)
    choice: str | None = Field(default=None, max_length=131072)


class AdjustModel(BaseModel):
    model: str
    effort: str


def router(runtime):
    api = APIRouter(prefix="/native/v1")
    state = runtime.state

    def resolve(instance_id: str):
        thread = state.threads.get(instance_id)
        if not thread:
            raise HTTPException(404, "The saved thread reference is unavailable.")
        target_id = UUID(thread["target"])
        target = state.active_targets.get(target_id)
        if not target:
            raise HTTPException(404, "The original connection is unavailable.")
        return target, thread

    def receipt(instance_id, key, recorded):
        status = {
            "queued": "running",
            "inProgress": "running",
            "rejected": "failed",
        }.get(recorded["state"], recorded["state"])
        return {
            "request_id": str(key),
            "instance_id": instance_id,
            "output_entry_id": recorded.get("output_entry_id"),
            "state": status,
            "error_code": recorded.get("message"),
        }

    async def reading_state(instance_id, target, thread):
        live = (
            await runtime.activity(target, thread["id"])
            if not thread["archived"]
            else {"actions": []}
        )
        key = live.pop("request_id", None)
        latest = None
        if key:
            latest = receipt(instance_id, key, live)
        elif live.get("state") == "idle":
            for key, operation in reversed(state.commands.items()):
                if (
                    operation.get("target_id") == str(target.id)
                    and operation.get("thread_id") == thread["id"]
                ):
                    if target.peer and operation["state"] in (
                        "pending",
                        "queued",
                        "running",
                        "uncertain",
                    ):
                        operation = await runtime.reconcile(UUID(key), operation)
                    latest = receipt(instance_id, key, operation)
                    if target.connector.observe and latest["state"] in ("pending", "running"):
                        latest = None
                    break
        decisions = [decision_view(d, key) for d in live.pop("decisions", [])] if key else []
        if decisions:
            live["actions"].append("answer")
        text = live.pop("reply", "")
        return {"started_at_ms": None, **live, "turn": latest, "requests": decisions, "text": text}

    def decision_view(decision, key, choice=None):
        return {
            "id": decision["id"],
            "request_id": str(key),
            "question_entry_id": decision["id"],
            "prompt": decision["prompt"],
            "closed": choice is not None,
            "choice": choice,
        }

    @api.get("/meta")
    async def meta():
        return {
            "service": "jet",
            "api_major": 1,
            "deployment": {
                "id": "66701167-f317-4eb7-b9af-122f9170f726",
                "label": "Jet",
            },
            "server_time": now(),
            "capabilities": ["coding_turns"],
            "connectors": descriptions(),
        }

    @api.get("/instances")
    async def instances(lifecycle: str = "open", cursor: str | None = None):
        archived = lifecycle == "ended"
        targets = state.active_targets
        cursors = json.loads(cursor) if cursor else {str(key): None for key in targets}
        next_cursors = {}
        offline = set()

        async def read(target):
            key = str(target.id)
            try:
                result = await runtime.directory(target, cursors[key], archived=archived)
            except (
                HTTPException,
                ssh.SshError,
                ConnectorError,
                Disconnected,
                httpx.TransportError,
                OSError,
                TimeoutError,
            ):
                offline.add(key)
                if cursors[key] is not None:
                    return []
                return [
                    native_instance(ref, target, item, "offline")
                    for ref, item in state.offline_threads(key, archived)
                ]
            if result["next_cursor"]:
                next_cursors[key] = result["next_cursor"]
            observed = state.remember_threads(result["items"])
            if cursors[key] is None:
                state.remember_listing(key, archived, observed)
            return [
                {
                    **native_instance(ref, target, item),
                    "waiting_for_decision": bool(
                        item.get("waiting_for_decision")
                        or (runtime.active_turn(target, item["id"]) or {}).get("decisions")
                    ),
                }
                for ref, item in observed.items()
            ]

        results = await asyncio.gather(
            *(read(target) for key, target in targets.items() if str(key) in cursors)
        )
        directory = page(
            [item for group in results for item in group],
            json.dumps(next_cursors) if next_cursors else None,
        )

        directory["hosts"] = [
            {
                "id": str(target.id),
                "label": target.label,
                "address": f"{target.account}@{target.hostname}",
                "transport": runtime.public(target)["active_route"] or "offline",
                "direct": target.direct,
                "tool": target.connector.name,
                "offline": str(target.id) in offline,
            }
            for target in targets.values()
            if str(target.id) in cursors
        ]
        return directory

    @api.post("/instances")
    async def create(body: NewThread, idempotency_key: Annotated[UUID, Header()]):
        target = state.active_targets.get(body.target_id)
        if target is None:
            raise HTTPException(404, "The selected connection is unavailable.")
        result = await runtime.create(
            target,
            idempotency_key,
            body.workspace,
            body.label,
            body.model or None,
            body.effort if body.effort not in ("", "default") else None,
        )
        thread = result.get("thread")
        if not thread:
            raise HTTPException(
                503 if result["state"] == "uncertain" else 400, result.get("message")
            )
        key = next(iter(state.remember_threads([thread])))
        return native_instance(key, target, thread)

    @api.get("/instances/{instance_id}")
    async def instance(instance_id: str):
        target, thread = resolve(instance_id)
        settings = thread if target.peer else state.settings(target.id, thread["id"])
        return JSONResponse(
            native_instance(instance_id, target, {**thread, **settings}),
            headers={"ETag": f'"{settings.get("revision", 0)}"'},
        )

    @api.get("/thread-reference")
    async def source_thread(target_id: UUID, thread_id: str):
        target = state.active_targets.get(target_id)
        if target is not None:
            history = await runtime.history(target, thread_id)
            thread = history["thread"]
        else:
            raise HTTPException(404, "The requested thread connection is unavailable.")
        key = next(iter(state.remember_threads([thread])))
        return native_instance(key, target, thread)

    @api.patch("/instances/{instance_id}/settings")
    async def settings(
        instance_id: str,
        body: AdjustModel,
        if_match: Annotated[str, Header()],
        idempotency_key: Annotated[UUID, Header()],
    ):
        target, thread = resolve(instance_id)
        selection = body.model_dump()
        if selection["effort"] == "default":
            selection["effort"] = None
        updated = await runtime.manage(target, thread["id"], selection, int(if_match.strip('"')))
        state.remember_threads([updated])
        return native_instance(instance_id, target, updated)

    @api.get("/instances/{instance_id}/preview")
    async def preview(instance_id: str, path: str):
        target, thread = resolve(instance_id)
        return await runtime.preview(target, thread["id"], path)

    @api.get("/instances/{instance_id}/git")
    async def git(instance_id: str):
        target, thread = resolve(instance_id)
        return await runtime.git(target, thread["id"])

    @api.post("/instances/{instance_id}/commands")
    async def command(instance_id: str, body: ThreadCommand):
        target, thread = resolve(instance_id)
        if thread.get("archived"):
            raise HTTPException(409, "Reopen the thread first.")
        result = await runtime.command(target, thread["id"], body.key, body.name, body.text)
        if branch := result.get("thread"):
            reference = next(iter(state.remember_threads([branch])))
            return {"instance": native_instance(reference, target, branch)}
        return result

    @api.get("/conversations/{instance_id}/entries")
    async def history(instance_id: str, cursor: str | None = None):
        target, thread = resolve(instance_id)
        entries = await runtime.history(target, thread["id"], cursor)
        return {
            "items": [
                {
                    "id": item["id"],
                    "sequence": index,
                    "kind": "input" if item["role"] == "user" else "result",
                    "text": item["text"],
                    "at": item.get("at") or now(),
                    "work": item.get("work"),
                }
                for index, item in enumerate(entries["items"], 1)
            ],
            "previous_cursor": entries["next_cursor"],
            "context": entries.get("context"),
            "next_cursor": None,
        }

    @api.get("/instances/{instance_id}/coding")
    async def coding(instance_id: str):
        target, thread = resolve(instance_id)
        return await reading_state(instance_id, target, thread)

    @api.get("/instances/{instance_id}/events")
    async def events(instance_id: str):
        resolve(instance_id)

        async def stream():
            previous = None
            while not runtime.stopping.is_set():
                try:
                    snapshot = await reading_state(instance_id, *resolve(instance_id))
                except (
                    HTTPException,
                    ssh.SshError,
                    ConnectorError,
                    Conflict,
                    Disconnected,
                    ValueError,
                    httpx.TransportError,
                    OSError,
                    TimeoutError,
                ):
                    yield 'event: unavailable\ndata: {"message":"Thread status unavailable."}\n\n'
                    return
                if snapshot == previous:
                    yield ": keep-alive\n\n"
                else:
                    previous = snapshot
                    yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
                try:
                    async with asyncio.timeout(1):
                        await runtime.stopping.wait()
                except TimeoutError:
                    pass

        return StreamingResponse(stream(), media_type="text/event-stream")

    @api.post("/instances/{instance_id}/turns", status_code=202)
    async def send(instance_id: str, body: NewTurn, idempotency_key: Annotated[UUID, Header()]):
        target, thread = resolve(instance_id)
        if thread["archived"]:
            raise HTTPException(409, "This remote thread does not accept that input.")
        result = await runtime.send(
            target, thread["id"], idempotency_key, body.text, None, None, body.attachments
        )
        if result["state"] == "rejected":
            raise HTTPException(409, result.get("message", "The message was rejected."))
        return receipt(instance_id, idempotency_key, state.commands[str(idempotency_key)])

    @api.put("/uploads/{instance_id}/files/{digest}/content")
    async def upload(instance_id: str, digest: str, request: Request):
        target, thread = resolve(instance_id)
        await runtime.upload(target, thread["id"], digest, request.stream())
        return {"hash": digest}

    @api.get("/instances/{instance_id}/turns/{request_id}")
    async def turn(instance_id: str, request_id: UUID):
        target, thread = resolve(instance_id)
        command = state.commands.get(str(request_id), {})
        if (command.get("target_id"), command.get("thread_id")) != (str(target.id), thread["id"]):
            raise HTTPException(404, "This turn was not found on the selected thread.")
        return receipt(instance_id, request_id, await runtime.reconcile(request_id, command))

    @api.get("/instances/{instance_id}/turns/{request_id}/work")
    async def work_report(instance_id: str, request_id: UUID):
        target, thread = resolve(instance_id)
        return await runtime.work_report(target, thread["id"], request_id)

    @api.post("/instances/{instance_id}/turns/{request_id}/{action}", status_code=202)
    async def control(
        instance_id: str,
        request_id: UUID,
        action: str,
        body: Control,
        idempotency_key: Annotated[UUID, Header()],
    ):
        if action not in ("steer", "interrupt"):
            raise HTTPException(404, "Unknown turn control.")
        target, thread = resolve(instance_id)
        active = await runtime.activity(target, thread["id"])
        if active and active.get("request_id") == str(request_id) and active.get("turn_id"):
            outcome = await runtime.control(
                target, thread["id"], active["turn_id"], idempotency_key, action, text=body.text
            )
            status = outcome["state"]
        else:
            status = "target_finished"
        if status == "rejected":
            raise HTTPException(409, "The remote runtime rejected the control.")
        return {
            "instance_id": instance_id,
            "request_id": str(request_id),
            "action": action,
            "state": status,
        }

    @api.post("/instances/{instance_id}/turns/{request_id}/requests/{decision_id}/answer")
    async def answer(
        instance_id: str,
        request_id: UUID,
        decision_id: str,
        body: Control,
        idempotency_key: Annotated[UUID, Header()],
    ):
        target, thread = resolve(instance_id)
        active = await runtime.activity(target, thread["id"])
        if not active or active.get("request_id") != str(request_id) or not active.get("turn_id"):
            raise HTTPException(409, "The selected request is no longer active.")
        decision = next((d for d in active["decisions"] if d["id"] == decision_id), None)
        if not decision:
            raise HTTPException(409, "The selected request is no longer active.")
        outcome = await runtime.control(
            target,
            thread["id"],
            active["turn_id"],
            idempotency_key,
            "answer",
            request_id=decision_id,
            choice=body.choice,
        )
        if outcome["state"] != "delivered":
            raise HTTPException(
                409, outcome.get("message", "The request did not accept an answer.")
            )
        return decision_view(
            decision,
            request_id,
            "Form submitted" if decision.get("kind") == "form" else body.choice,
        )

    return api
