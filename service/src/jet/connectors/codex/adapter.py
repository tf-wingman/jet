import asyncio
import hashlib
import json
from contextlib import suppress
from uuid import UUID, uuid5

from ... import ssh
from ...state import Conflict
from ...work import command, excerpt, files, status
from ..base import (
    ObservedTurn,
    SshConnector,
    context_usage,
    input_delivered,
    queue_input,
    selected_choice,
    summary,
)
from . import usage_reader
from .client import Codex, CodexDisconnected, CodexError


def thread_summary(native):
    return summary(
        native["id"],
        native.get("name") or native.get("preview"),
        native["cwd"],
        native.get("updatedAt"),
        native.get("status", {}).get("type"),
    )


class CodexConnector(SshConnector[Codex]):
    id = "codex"
    name = "Codex"
    start_command = ("codex", "app-server", "daemon", "start")
    native_archive = True
    actions = ("interrupt", "steer")

    def connect(self, settings):
        return Codex.connect(settings.ssh_alias)

    async def probe(self, remote):
        account = await remote.call("account/read", {"refreshToken": False})
        if account.get("requiresOpenaiAuth") and not account.get("account"):
            raise ValueError("Sign in to Codex on the selected host.")
        return remote.version

    async def directory(self, remote, cursor, archived):
        page = await remote.list_threads(cursor, archived=archived)
        rows = [thread_summary(row) for row in page["data"]]
        if not archived:
            # A separate CLI process is invisible to this daemon's active set.
            # Only fetch a turn summary for rollouts which still have a writer.
            candidates = [
                row for row in page["data"] if row.get("status", {}).get("type") == "notLoaded"
            ]
            with suppress(ssh.SshError, OSError, TimeoutError):
                async with asyncio.timeout(3):
                    writers = await remote.rollout_writers(candidates)
                    for native, row in zip(page["data"], rows, strict=True):
                        if row["id"] in writers:
                            with suppress(CodexError, CodexDisconnected):
                                if await observed_turn(remote, native, writing=True):
                                    row["activity"] = "active"
        return rows, page["nextCursor"]

    async def read(self, remote, thread):
        return thread_summary(await remote.read_thread(thread))

    async def read_with_context(self, remote, thread):
        native = await remote.read_thread(thread)
        usage = None
        # thread/read omits token counts. Never resume a CLI thread just to obtain them.
        if path := native.get("path"):
            with suppress(ssh.SshError, OSError, TimeoutError, ValueError, TypeError):
                async with asyncio.timeout(2):
                    counts = await ssh.reader(remote.alias, usage_reader, path, thread)
                    if counts:
                        usage = context_usage(*counts)
        return thread_summary(native), usage

    async def observe(self, remote, thread):
        return await observed_turn(remote, await remote.read_thread(thread))

    async def history(self, remote, thread, cursor, attach_work):
        page = await remote.list_turns(thread, cursor)
        return codex_messages(page["data"], attach_work), page["nextCursor"]

    async def manage(self, remote, thread, changes):
        native = await remote.read_thread(thread)
        if await observed_turn(remote, native):
            raise Conflict("Wait for this turn to finish before changing the thread.")
        if "title" in changes:
            await remote.rename(thread, changes["title"])
            native["name"] = changes["title"]
        if "archived" in changes:
            method = "thread/archive" if changes["archived"] else "thread/unarchive"
            await remote.call(method, {"threadId": thread})

        return thread_summary(native)

    async def models(self, remote, settings, workspace):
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

    async def create(self, remote, workspace, title, key, model):
        return thread_summary(await remote.create(workspace, title, model))

    async def command(self, remote, thread, name, text, key):
        if name == "compact":
            native = await remote.read_thread(thread)
            if await observed_turn(remote, native):
                raise Conflict("Wait for this turn to finish before compacting.")
            await remote.resume(thread, native["cwd"])
            await remote.call("thread/compact/start", {"threadId": thread})
            return {"message": "Codex accepted the compaction request."}
        if name not in ("fork", "btw"):
            return await super().command(remote, thread, name, text, key)
        params = {"threadId": thread, "excludeTurns": True, "ephemeral": name == "btw"}
        if name == "fork" and getattr(remote, "jet_tools", None):
            params["config"] = remote.jet_tools
        if name == "btw":
            params.update(
                approvalPolicy="never",
                sandbox="read-only",
                developerInstructions="This is a temporary side question. Treat inherited history "
                "as context only. Answer directly in Markdown. Do not call tools or take actions.",
            )
        branch = (await remote.call("thread/fork", params))["thread"]
        if not branch.get("id") or branch["id"] == thread:
            raise Conflict("Codex did not create a separate thread.")
        if name == "fork":
            child = thread_summary(branch)
            title = "Fork · " + child["title"].splitlines()[0][:180]
            # The fork already exists even if naming it fails.
            with suppress(CodexError, CodexDisconnected):
                await remote.rename(child["id"], title)
                child["title"] = title
            return {"thread": child}
        if not branch.get("ephemeral"):
            raise Conflict("Codex could not open a temporary conversation.")
        return {"answer": await remote.ask_side(branch["id"], text, str(key))}

    async def answer(self, remote, thread, turn_id, decision, choice):
        result = selected_choice(decision, choice)
        if decision.get("mcp_form"):
            result = {"action": choice, "content": {} if choice == "accept" else None}
        elif question := decision.get("mcp_question"):
            label = "Allow" if choice == "accept" else "Cancel"
            result = {"answers": {question: {"answers": [label]}}}
        await remote.send({"id": decision["native_id"], "result": result})
        return True

    async def control(self, remote, thread, turn_id, key, action, text):
        if action == "interrupt":
            await remote.interrupt(thread, turn_id)
        elif action == "steer" and text and text.strip():
            await remote.steer(thread, turn_id, text, str(key))
        else:
            raise ValueError("Choose a supported action and supply any required text.")

    async def steer(self, remote, thread, turn, key, text, attachments):
        turn_id = turn["turn_id"]
        try:
            await remote.steer(thread, turn_id, text, str(key), attachments=attachments)
        except CodexError as error:
            if str(error) == "no active turn to steer":
                return None
            raise
        return turn_id

    async def run(self, remote, thread, turn, model, effort, stage, record):
        key = turn["key"]
        native = await remote.read_thread(thread)
        observed = await observed_turn(remote, native)
        if observed and not observed.steerable_id:
            raise Conflict("Send this message in the Codex process running the turn.")
        attachments = await stage()
        if observed:
            # A shared daemon can accept turn/steer without subscribing to
            # approvals. A separate CLI's rollout is strictly read-only.
            turn_id = observed.steerable_id
            if await self.steer(
                remote, thread, {"turn_id": turn_id}, key, turn["text"], attachments
            ):
                turn["started_at_ms"] = observed.started_at_ms or turn["started_at_ms"]
                turn["observed"] = observed
                queue_input(turn, key, turn["text"], attachments)
                record("running", turn_id=turn_id)
                await follow_external(remote, thread, turn, record)
                return
        await remote.resume(thread, native["cwd"])
        result = await remote.start(
            thread,
            turn["text"],
            str(key),
            model=model,
            effort=effort,
            attachments=attachments,
        )
        record("running", turn_id=result["turn"]["id"])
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
        record(terminal, output_entry_id=output_id)

    async def find_turn(self, remote, thread, key):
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


async def observed_turn(
    remote: Codex, thread: dict, *, tracking=None, writing=False
) -> ObservedTurn | None:
    status = thread.get("status", {})
    if status.get("type") not in ("active", "notLoaded"):
        return None
    # Read without resuming, subscribing to approvals, or taking ownership.
    # The summary may omit later user messages. Check the full current turn
    # only while waiting for delivery on a connection without a subscription.
    pending = tracking and tracking["waiting"]
    page = await remote.list_turns(thread["id"], limit=1, view="full" if pending else "summary")
    latest = next(iter(page["data"]), {})
    if pending and latest.get("id") == tracking["turn_id"]:
        for item in latest.get("items", []):
            record_user_input(tracking, item)
    live = latest.get("status") == "inProgress"
    if status["type"] == "notLoaded" and not live:
        # A different app-server reconstructs an unfinished rollout as interrupted.
        # An explicit abort, on the other hand, carries a completion timestamp.
        if (
            latest.get("status") != "interrupted"
            or latest.get("completedAt") is not None
            or latest.get("durationMs") is not None
            or latest.get("startedAt") is None
            or (not writing and not await remote.writing_rollout(thread))
        ):
            return None
        live = True
    # The daemon can announce activity before the new turn is visible in history.
    started = latest.get("startedAt") if live else None
    # Summary views can omit intermediate messages and tool activity for an entire turn.
    # The thread timestamp advances as Codex persists those items.
    progress = (thread.get("updatedAt"), latest)
    revision = hashlib.blake2s(json.dumps(progress, sort_keys=True).encode(), digest_size=12)
    return ObservedTurn(
        revision=revision.hexdigest(),
        steerable_id=latest.get("id") if live and status["type"] == "active" else None,
        started_at_ms=int(started * 1000) if started is not None else None,
        waiting_for_input=bool(
            {"waitingOnApproval", "waitingOnUserInput"}.intersection(status.get("activeFlags", []))
        ),
    )


def record_user_input(turn, item):
    if item.get("type") == "userMessage" and (client_id := item.get("clientId")):
        try:
            input_delivered(turn, UUID(client_id))
        except ValueError:
            pass  # Other clients can use arbitrary client IDs.


async def follow_external(remote, thread, turn, record):
    while True:
        observed = await observed_turn(remote, await remote.read_thread(thread), tracking=turn)
        if not observed or observed.steerable_id != turn["turn_id"]:
            page = await remote.list_turns(thread)
            for entry in page["data"]:
                if entry["id"] == turn["turn_id"] and entry["status"] != "inProgress":
                    record(entry["status"])
                    return
            raise CodexDisconnected("Codex no longer reports the steered turn.")
        turn["observed"] = observed
        await asyncio.sleep(1)


def mcp_approval(method, params):
    """Offer one-shot decisions only. Persistent grants can edit native policy."""
    if method == "mcpServer/elicitation/request":
        meta = params.get("_meta") or {}
        if meta.get("codex_approval_kind") != "mcp_tool_call" or params.get("mode") != "form":
            return
        name = params.get("serverName", "MCP")
        detail = params.get("message") or "Review this tool call."
        if meta.get("tool_params") is not None:
            detail += "\n" + json.dumps(meta["tool_params"], ensure_ascii=False)
        reply = {"mcp_form": True}
    elif method == "item/tool/requestUserInput":
        questions = params.get("questions", [])
        if len(questions) != 1 or not questions[0]["id"].startswith("mcp_tool_call_approval"):
            return
        question = questions[0]
        labels = {item["label"] for item in question.get("options") or []}
        if not {"Allow", "Cancel"} <= labels:
            return
        name, detail = "MCP", question["question"]
        reply = {"mcp_question": question["id"]}
    else:
        return
    return {
        **reply,
        "prompt": {
            "title": f"{name} approval",
            "detail": detail,
            "choices": [
                {"id": "accept", "label": "Approve once"},
                {"id": "cancel", "label": "Cancel"},
            ],
        },
    }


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
        if method == "thread/tokenUsage/updated":
            usage = params["tokenUsage"]
            turn["context"] = context_usage(
                usage["last"].get("totalTokens"), usage.get("modelContextWindow")
            )
        elif method == "item/started":
            record_user_input(turn, params["item"])
        elif method == "item/agentMessage/delta":
            turn["reply"] = (turn["reply"] + params["delta"])[-131072:]
        elif method == "turn/completed":
            return params["turn"]["status"]
        elif method == "serverRequest/resolved":
            decision_id = str(uuid5(turn["key"], str(params["requestId"])))
            turn["decisions"].pop(decision_id, None)
        elif "id" in frame and (approval := mcp_approval(method, params)):
            decision_id = str(uuid5(turn["key"], str(frame["id"])))
            turn["decisions"][decision_id] = {
                **approval,
                "id": decision_id,
                "native_id": frame["id"],
            }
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
            attach_work(evidence, codex_work(turn_items))
            if evidence.get("work"):
                items.append(evidence)
        else:
            attach_work(reply, codex_work(turn_items))
    return items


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
