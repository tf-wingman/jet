"""Adapt local session records to the desktop and terminal reader's shared wire contract."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from . import ssh
from .attachments import Attachment
from .codex import CodexError
from .native_cluster import NativeCluster
from .opencode import OpenCodeError

DIRECT = "ssh"
TOOLS = {"codex": "Codex", "opencode": "OpenCode"}


def now():
    return datetime.now(UTC).isoformat()


def page(items, cursor=None):
    return {"items": items, "next_cursor": cursor, "as_of": now(), "snapshot": "local"}


def native_instance(key, target, thread, reachability="reachable"):
    if upstream := thread.get("cluster_instance"):
        return {
            **upstream,
            "id": key,
            "conversation_id": key if upstream.get("conversation_id") else None,
            "cluster_url": thread["cluster_url"],
            "reachability": upstream["reachability"]
            if reachability == "reachable"
            else reachability,
        }
    return {
        "id": key,
        "label": thread["title"],
        "node": {"id": str(target.id), "label": target.label},
        "group": {"id": DIRECT, "label": TOOLS[target.provider]},
        "base_group": "direct",
        "workspace": thread["workspace"],
        "connector": target.provider,
        "model": thread.get("model") or "",
        "effort": thread.get("effort") or "",
        "status": "ended" if thread.get("archived") else "idle",
        "reachability": reachability,
        "conversation_id": key,
        "ended_at": None,
    }


class NewThread(BaseModel):
    node_id: str
    label: str = Field(min_length=1, max_length=200)
    workspace: str = Field(min_length=1, max_length=4096)
    harness_id: str
    template_id: str = DIRECT
    model: str | None = None
    effort: str | None = None


class NewTurn(BaseModel):
    text: str = Field(max_length=131072)
    attachments: list[Attachment] = Field(default_factory=list, max_length=32)


class Control(BaseModel):
    text: str | None = Field(default=None, max_length=131072)
    choice: str | None = Field(default=None, max_length=131072)


class AdjustModel(BaseModel):
    model: str
    effort: str


def router(runtime):
    api = APIRouter(prefix="/native/v1")
    state = runtime.state

    def clusters():
        return [
            NativeCluster(profile)
            for profile in (runtime.clusters.active.values() if runtime.clusters else ())
        ]

    def translate_turn(instance_id, receipt):
        if receipt is None:
            return None
        return {**receipt, "instance_id": instance_id, "conversation_id": instance_id}

    def translate_state(instance_id, snapshot):
        return {**snapshot, "turn": translate_turn(instance_id, snapshot.get("turn"))}

    async def across_clusters(path):
        async def read(cluster):
            try:
                return cluster, await cluster.list(path)
            except httpx.HTTPError, HTTPException, OSError, TimeoutError:
                return cluster, []

        return await asyncio.gather(*(read(cluster) for cluster in clusters()))

    def resolve(instance_id: str):
        thread = state.threads.get(instance_id)
        if not thread:
            raise HTTPException(404, "The saved thread reference is unavailable.")
        target_id = UUID(thread["target"])
        if thread.get("cluster_instance") and runtime.clusters:
            profile = runtime.clusters.active.get(target_id)
            if profile:
                return NativeCluster(profile), thread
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
            "conversation_id": instance_id,
            "input_entry_id": str(key),
            "output_entry_id": recorded.get("output_entry_id"),
            "state": status,
            "error_code": recorded.get("message"),
            "created_at": recorded.get("created_at", now()),
        }

    def reading_state(instance_id, target, thread):
        current = runtime.turns.get((target.id, thread["id"]))
        latest = None
        for key, operation in reversed(state.commands.items()):
            if (
                operation.get("target_id") == str(target.id)
                and operation.get("thread_id") == thread["id"]
            ):
                latest = receipt(instance_id, key, operation)
                break
        actions = [] if current or thread["archived"] else ["send"]
        decisions = []
        if current and current.get("turn_id"):
            if target.provider == "codex":
                actions.extend(("steer", "interrupt"))
            decisions = [
                decision_view(decision, current["key"])
                for decision in current["decisions"].values()
                if not decision.get("submitting")
            ]
            if decisions:
                actions.append("answer")
        return {
            "actions": actions,
            "turn": latest,
            "requests": decisions,
            "text": current["reply"] if current else "",
        }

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
            "service": "air_command",
            "api_major": 1,
            "deployment": {
                "id": "66701167-f317-4eb7-b9af-122f9170f726",
                "label": "SSH connections",
            },
            "server_time": now(),
            "capabilities": ["coding_turns"],
            "public_web_bases": {},
        }

    @api.get("/nodes")
    async def nodes():
        local = [
            {
                "id": str(target.id),
                "ssh": {
                    "user": target.account,
                    "host": f"{target.label} · {TOOLS[target.provider]}",
                },
                "connector": target.provider,
                "reachability": "reachable",
            }
            for target in state.active_targets.values()
        ]
        for cluster, items in await across_clusters("nodes"):
            for item in items:
                id = cluster.catalog_id(item["id"])
                local.append(
                    {
                        **item,
                        "id": id,
                        "source": str(cluster.profile.id),
                        "ssh": {
                            **item["ssh"],
                            "host": f"{cluster.profile.label} · {item['ssh']['host']}",
                        },
                    }
                )
        return page(local)

    async def group_and_templates(cluster):
        groups = await cluster.list("groups")
        direct = next(
            (
                row
                for row in groups
                if row["base_group"] == "direct"
                and row["origin"] == "built_in"
                and not row["retired_at"]
            ),
            None,
        )
        if direct is None:
            return None, []
        templates = await cluster.list("templates")
        eligible = set(direct["compatible_template_ids"])
        return direct, [row for row in templates if row["id"] in eligible and not row["retired_at"]]

    async def templates_for_all():
        async def read(cluster):
            try:
                _, templates = await group_and_templates(cluster)
                return [
                    {
                        **item,
                        "id": cluster.catalog_id(item["id"]),
                        "source": str(cluster.profile.id),
                        "name": f"{cluster.profile.label} · {item['name']}",
                    }
                    for item in templates
                ]
            except httpx.HTTPError, HTTPException, OSError, TimeoutError:
                return []

        records = await asyncio.gather(*(read(cluster) for cluster in clusters()))
        return [{"id": DIRECT, "name": "Independent SSH"}] + [
            record for entries in records for record in entries
        ]

    @api.get("/groups")
    async def groups():
        return page(
            [
                {
                    "id": DIRECT,
                    "base_group": "direct",
                    "origin": "built_in",
                    "compatible_template_ids": [row["id"] for row in await templates_for_all()],
                }
            ]
        )

    @api.get("/templates")
    async def templates():
        return page(await templates_for_all())

    @api.get("/harnesses")
    async def harnesses():
        items = [
            {
                "id": name,
                "name": "Remote service",
                "connector": name,
                "compatible_template_ids": [DIRECT],
            }
            for name in TOOLS
            if any(target.provider == name for target in state.active_targets.values())
        ]
        for cluster, remote in await across_clusters("harnesses"):
            items.extend(
                {
                    **item,
                    "id": cluster.catalog_id(item["id"]),
                    "compatible_template_ids": [
                        cluster.catalog_id(id) for id in item["compatible_template_ids"]
                    ],
                }
                for item in remote
            )
        return page(items)

    def node_source(node_id: str):
        prefix, delimiter, _ = node_id.partition(":")
        id = UUID(prefix)
        if delimiter and runtime.clusters:
            profile = runtime.clusters.active.get(id)
            if profile:
                return NativeCluster(profile)
        elif not delimiter and id in state.active_targets:
            return state.active_targets[id]
        raise HTTPException(404, "The selected node connection is unavailable.")

    @api.get("/coding-tools")
    async def tools(node_id: str):
        target = node_source(node_id)
        if isinstance(target, NativeCluster):
            return await target.get("coding-tools", params={"node_id": target.original(node_id)})
        return [
            {
                "connector": target.provider,
                "models": [
                    {"model": model["id"], "efforts": model["efforts"] or ["default"]}
                    for model in await runtime.models(target)
                ],
            }
        ]

    @api.get("/instances")
    async def instances(lifecycle: str = "open", cursor: str | None = None):
        archived = lifecycle == "ended"
        targets = state.active_targets
        cluster_targets = {cluster.profile.id: cluster for cluster in clusters()}
        targets.update(cluster_targets)
        cursors = json.loads(cursor) if cursor else {str(key): None for key in targets}
        next_cursors = {}

        async def read(target):
            key = str(target.profile.id if isinstance(target, NativeCluster) else target.id)
            try:
                if isinstance(target, NativeCluster):
                    records, cursor = await target.directory(lifecycle, cursors[key])
                    result = {"items": records, "next_cursor": cursor}
                else:
                    result = await runtime.directory(target, cursors[key], archived=archived)
            except (
                HTTPException,
                ssh.SshError,
                CodexError,
                OpenCodeError,
                httpx.TransportError,
                OSError,
                TimeoutError,
            ):
                return [
                    native_instance(ref, target, item, "offline")
                    for ref, item in state.threads.items()
                    if item["target"] == key and item.get("archived") == archived
                ][:50]
            if result["next_cursor"]:
                next_cursors[key] = result["next_cursor"]
            return [
                native_instance(ref, target, item)
                for ref, item in state.remember_threads(result["items"]).items()
            ]

        results = await asyncio.gather(
            *(read(target) for key, target in targets.items() if str(key) in cursors)
        )
        return page(
            [item for group in results for item in group],
            json.dumps(next_cursors) if next_cursors else None,
        )

    @api.post("/instances")
    async def create(body: NewThread, idempotency_key: Annotated[UUID, Header()]):
        target = node_source(body.node_id)
        if isinstance(target, NativeCluster):
            direct, _ = await group_and_templates(target)
            if not direct:
                raise HTTPException(409, "The selected cluster has no Direct Coding group.")
            data = {
                "actor": {"kind": "commander"},
                "node_id": target.original(body.node_id),
                "label": body.label,
                "workspace": body.workspace,
                "group_id": direct["id"],
                "template_id": target.original(body.template_id),
                "harness_id": target.original(body.harness_id),
            }
            if body.model:
                data["model"] = body.model
            if body.effort:
                data["effort"] = body.effort
            record = target.record(await target.command("POST", "instances", data, idempotency_key))
            key = next(iter(state.remember_threads([record])))
            return native_instance(key, target, record)
        if body.harness_id != target.provider:
            raise HTTPException(409, "Choose the coding tool configured for this SSH target.")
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
        if isinstance(target, NativeCluster):
            record, etag = await target.instance(thread["id"])
            state.remember_threads([record])
            return JSONResponse(
                native_instance(instance_id, target, record),
                headers={"ETag": etag} if etag else None,
            )
        settings = state.settings(target.id, thread["id"])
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
        elif runtime.clusters and (profile := runtime.clusters.active.get(target_id)):
            target = NativeCluster(profile)
            thread, _ = await target.instance(str(UUID(thread_id)))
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
        if isinstance(target, NativeCluster):
            raw = await target.command(
                "PATCH", f"instances/{thread['id']}/settings", selection, idempotency_key, if_match
            )
            record = target.record(raw)
            state.remember_threads([record])
            return native_instance(instance_id, target, record)
        if selection["effort"] == "default":
            selection["effort"] = None
        updated = await runtime.manage(target, thread["id"], selection, int(if_match.strip('"')))
        state.remember_threads([updated])
        return native_instance(instance_id, target, updated)

    @api.get("/conversations/{instance_id}/entries")
    async def history(instance_id: str, cursor: str | None = None):
        target, thread = resolve(instance_id)
        if isinstance(target, NativeCluster):
            conversation = thread["cluster_instance"].get("conversation_id")
            if not conversation:
                raise HTTPException(404, "The cluster has not opened a conversation.")
            params = {"cursor": cursor} if cursor else {}
            return await target.get(f"conversations/{conversation}/entries", params=params)
        entries = await runtime.history(target, thread["id"], cursor)
        return {
            "items": [
                {
                    "id": item["id"],
                    "sequence": index,
                    "kind": "input" if item["role"] == "user" else "result",
                    "actor": {"kind": "commander" if item["role"] == "user" else "agent"},
                    "text": item["text"],
                    "commander_text": item["text"] if item["role"] == "user" else None,
                    "at": item.get("at") or now(),
                    "attachments": [],
                    "work": item.get("work"),
                }
                for index, item in enumerate(entries["items"], 1)
            ],
            "previous_cursor": entries["next_cursor"],
            "next_cursor": None,
        }

    @api.get("/instances/{instance_id}/coding")
    async def coding(instance_id: str):
        target, thread = resolve(instance_id)
        if isinstance(target, NativeCluster):
            result = await target.get(f"instances/{thread['id']}/coding")
            return translate_state(instance_id, result)
        return reading_state(instance_id, target, thread)

    @api.get("/instances/{instance_id}/events")
    async def events(instance_id: str):
        target, thread = resolve(instance_id)

        if isinstance(target, NativeCluster):

            async def cluster_events():
                async with (
                    target.connect() as remote,
                    remote.stream("GET", f"instances/{thread['id']}/events") as response,
                ):
                    response.raise_for_status()
                    async for chunk in response.aiter_lines():
                        if chunk.startswith("data:"):
                            payload = json.loads(chunk[5:])
                            if "turn" in payload:
                                payload = translate_state(instance_id, payload)
                            chunk = "data: " + json.dumps(payload)
                        yield chunk + "\n"

            return StreamingResponse(cluster_events(), media_type="text/event-stream")

        async def stream():
            previous = None
            while True:
                snapshot = reading_state(instance_id, target, thread)
                if snapshot == previous:
                    yield ": keep-alive\n\n"
                else:
                    previous = snapshot
                    yield f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @api.post("/instances/{instance_id}/turns", status_code=202)
    async def send(instance_id: str, body: NewTurn, idempotency_key: Annotated[UUID, Header()]):
        target, thread = resolve(instance_id)
        if isinstance(target, NativeCluster):
            result = await target.command(
                "POST", f"instances/{thread['id']}/turns", body.model_dump(), idempotency_key
            )
            return translate_turn(instance_id, result)
        if thread["archived"]:
            raise HTTPException(409, "This remote thread does not accept that input.")
        await runtime.send(
            target, thread["id"], idempotency_key, body.text, None, None, body.attachments
        )
        return receipt(instance_id, idempotency_key, state.commands[str(idempotency_key)])

    @api.get("/uploads/{instance_id}/meta")
    async def upload_meta(instance_id: str):
        target, _ = resolve(instance_id)
        if isinstance(target, NativeCluster):
            raise HTTPException(409, "Upload cluster attachments through its File Store.")
        return {**await meta(), "service": "file_store"}

    @api.put("/uploads/{instance_id}/files/{digest}/content")
    async def upload(instance_id: str, digest: str, request: Request):
        target, thread = resolve(instance_id)
        if isinstance(target, NativeCluster):
            raise HTTPException(409, "Upload cluster attachments through its File Store.")
        if runtime.clusters:
            await runtime.clusters.require_independent(target, thread["id"])
        await runtime.files.put(target, thread["id"], digest, request.stream())
        return {"hash": digest}

    @api.get("/instances/{instance_id}/turns/{request_id}")
    async def turn(instance_id: str, request_id: UUID):
        target, thread = resolve(instance_id)
        if isinstance(target, NativeCluster):
            result = await target.get(f"instances/{thread['id']}/turns/{request_id}")
            return translate_turn(instance_id, result)
        command = state.commands.get(str(request_id), {})
        if (command.get("target_id"), command.get("thread_id")) != (str(target.id), thread["id"]):
            raise HTTPException(404, "This turn was not found on the selected thread.")
        return receipt(instance_id, request_id, await runtime.reconcile(request_id, command))

    @api.get("/instances/{instance_id}/turns/{request_id}/work")
    async def work_report(instance_id: str, request_id: UUID):
        target, thread = resolve(instance_id)
        if isinstance(target, NativeCluster):
            return await target.get(f"instances/{thread['id']}/turns/{request_id}/work")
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
        if isinstance(target, NativeCluster):
            result = await target.command(
                "POST",
                f"instances/{thread['id']}/turns/{request_id}/{action}",
                body.model_dump(exclude_none=True),
                idempotency_key,
            )
            return {**result, "instance_id": instance_id}
        active = runtime.active_turn(target, thread["id"])
        if active and active["key"] == request_id and active.get("turn_id"):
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
        if isinstance(target, NativeCluster):
            return await target.command(
                "POST",
                f"instances/{thread['id']}/turns/{request_id}/requests/{decision_id}/answer",
                body.model_dump(exclude_none=True),
                idempotency_key,
            )
        active = runtime.active_turn(target, thread["id"])
        if not active or active["key"] != request_id or not active.get("turn_id"):
            raise HTTPException(409, "The selected request is no longer active.")
        decision = active["decisions"].get(decision_id)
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
