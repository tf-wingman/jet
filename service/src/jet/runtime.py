"""Target routing and native thread execution shared by Jet clients."""

import asyncio
import base64
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime
from time import monotonic
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

import httpx

from . import git_reader, preview, ssh, work
from .attachments import MAX_ATTACHMENT_BYTES, Files
from .connectors.base import ConnectorError, Disconnected, ObservedTurn, SshConnector, queue_input
from .link import NotSent
from .state import Conflict, SshSettings, State, Target
from .tools.sync import configure as configure_tools


class ThreadWatch:
    """Share one read-only connection while clients are polling a thread."""

    def __init__(self):
        self.request = asyncio.Event()
        self.result = asyncio.get_running_loop().create_future()
        self.refresh_at = 0
        self.last = None

    async def read(self):
        if self.result.done() and monotonic() >= self.refresh_at:
            self.result = asyncio.get_running_loop().create_future()
            self.request.set()
        return await asyncio.shield(self.result)


class Runtime:
    def __init__(self, state: State):
        self.state = state
        self.files = Files(state.journal_file.parent)
        self.turns = {}
        self.watches = {}
        self.stopping = asyncio.Event()
        self.jobs = set()
        self.settings_locks = WeakValueDictionary()
        self.send_locks = WeakValueDictionary()
        self.work_reports = OrderedDict()
        self.sharing = None

    def public(self, target):
        return target.public(self.sharing.active(target) if self.sharing else None)

    def link(self, target):
        if not self.sharing or target.registration != "enabled":
            raise Disconnected("Session offline.")
        return self.sharing.link(target)

    async def probe(self, settings: SshSettings):
        account, hostname = await settings.connector.identity(settings)
        async with settings.connector.connect(settings) as remote:
            version = await settings.connector.probe(remote)
        return Target(
            **settings.model_dump(), id=uuid4(), account=account, hostname=hostname, version=version
        )

    async def verify(self, target: Target):
        if target.peer:
            raise Conflict("Verify a paired session through its host.")
        if isinstance(target.connector, SshConnector):
            account, host, session_id = await ssh.session_identity(
                target.ssh_alias,
                target.provider,
                None if target.session_id else target.id,
                (target.account, target.hostname),
            )
            if target.session_id and session_id != target.session_id:
                raise Conflict("This connection now reaches a different session.")
        else:
            account, host = await target.connector.identity(target)
            session_id = target.id
        if (target.account, target.hostname) != (account, host):
            raise Conflict("This connection now resolves to a different account or host.")
        return session_id

    async def register(self, settings: SshSettings):
        target = await self.probe(settings)
        for existing in self.state.targets.values():
            if existing.provider != target.provider or existing.registration == "detached":
                continue
            same_address = (existing.transport, existing.alias) == (target.transport, target.alias)
            same_account = (existing.account, existing.hostname) == (
                target.account,
                target.hostname,
            )
            if same_address and not same_account:
                raise Conflict("This address is already associated with a different session.")
            if same_address or (same_account and not existing.session_id):
                sid = await self.verify(existing)
                if not existing.session_id and self.state.targets.get(existing.id) == existing:
                    self.state.save_target(existing.model_copy(update={"session_id": sid}))
        session_id = await self.verify(target)
        return self.state.add(
            target.model_copy(update={"session_id": session_id, "id": session_id})
        )

    @asynccontextmanager
    async def remote(self, target: Target):
        session_id = await self.verify(target)
        if not target.session_id and self.state.targets.get(target.id) == target:
            # Upgrade existing profiles on first successful contact.
            self.state.save_target(target.model_copy(update={"session_id": session_id}))
        async with target.connector.connect(target) as remote:
            yield remote

    async def directory(self, target: Target, cursor=None, *, archived=False):
        if target.peer:
            page = await self.link(target).request("directory", cursor=cursor, archived=archived)
            for row in page["items"]:
                row["target"] = str(target.id)
            return page
        async with self.remote(target) as remote:
            rows, next_cursor = await target.connector.directory(remote, cursor, archived)
        items = []
        for row in rows:
            chosen = self.state.settings(target.id, row["id"])
            if not target.connector.native_archive and chosen.get("archived", False) != archived:
                continue
            item = {**row, "target": str(target.id), "archived": archived, **chosen}
            if turn := self.active_turn(target, row["id"]):
                item.update(activity="active", waiting_for_decision=bool(turn["decisions"]))
            elif (watch := self.watches.get((target.id, row["id"]))) and watch.last:
                item.update(activity="active", waiting_for_decision=watch.last.waiting_for_input)
            items.append(item)
        return {"items": items, "next_cursor": next_cursor}

    async def preview(self, target: Target, native_id: str, path: str):
        if target.peer:
            return await self.link(target).request("preview", thread=native_id, path=path)
        async with self.remote(target) as remote:
            thread = await target.connector.read(remote, native_id)
        return await preview.preview(target.ssh_alias, thread["workspace"], path)

    async def git(self, target: Target, native_id: str):
        if target.peer:
            return await self.link(target).request("git", thread=native_id)
        async with self.remote(target) as remote:
            thread = await target.connector.read(remote, native_id)
        result = await ssh.reader(target.ssh_alias, git_reader, thread["workspace"])
        if "error" in result:
            raise ValueError(result["error"])
        return result

    async def history(self, target: Target, native_id: str, cursor=None):
        if target.peer:
            page = await self.link(target).request("history", thread=native_id, cursor=cursor)
            page["thread"]["target"] = str(target.id)
            return page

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
            if cursor:
                native, usage = await target.connector.read(remote, native_id), None
            else:
                native, usage = await target.connector.read_with_context(remote, native_id)
            items, next_cursor = await target.connector.history(
                remote, native_id, cursor, attach_work
            )
        return {
            "thread": {
                **native,
                "target": str(target.id),
                **self.state.settings(target.id, native_id),
            },
            "context": usage,
            "items": items,
            "next_cursor": next_cursor,
        }

    async def work_report(self, target: Target, thread: str, request: UUID):
        if target.peer:
            return await self.link(target).request("work", thread=thread, key=str(request))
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
        if target.peer:
            result = await self.link(target).request(
                "manage", thread=thread, changes=changes, revision=revision
            )
            return {**result, "target": str(target.id)}
        lock = self.settings_locks.setdefault((target.id, thread), asyncio.Lock())
        async with lock:
            return await self.apply_settings(target, thread, changes, revision)

    async def apply_settings(self, target: Target, thread: str, changes: dict, revision: int):
        if self.active_turn(target, thread):
            raise Conflict("Wait for this turn to finish before changing the thread.")
        current = self.state.settings(target.id, thread)
        if current.get("revision", 0) != revision:
            raise Conflict("Refresh the thread before changing settings from an older view.")
        async with self.remote(target) as remote:
            native = await target.connector.manage(remote, thread, changes)
        preferences = self.state.change_settings(target.id, thread, changes)
        return {**native, "target": str(target.id), **preferences}

    async def models(self, target: Target, workspace: str | None = None):
        if target.peer:
            return await self.link(target).request("models", workspace=workspace)
        async with self.remote(target) as remote:
            return await target.connector.models(remote, target, workspace)

    async def command(self, target, thread, key, name, text=""):
        text = text.strip()
        if name == "btw" and not text:
            raise ValueError("Add a question after /btw.")
        if name != "btw" and text:
            raise ValueError(f"/{name} takes no arguments.")
        if target.peer:
            result = await self.link(target).request(
                "command", thread=thread, name=name, text=text, key=str(key)
            )
            if "thread" in result:
                result["thread"]["target"] = str(target.id)
            return result
        # Side questions never enter the main conversation or the on-disk journal.
        if name == "btw":
            async with self.remote(target) as remote:
                result = await target.connector.command(remote, thread, name, text, key)
            if not result["answer"].strip():
                raise Conflict("The coding tool returned an empty answer.")
            return result
        previous, fresh = self.state.reserve(target.id, key, name, [thread])
        unconfirmed = f"The tool did not confirm /{name}. Check the thread before trying again."
        if not fresh:
            if previous["state"] == "completed":
                return previous["result"]
            if previous["state"] != "rejected":
                raise Disconnected(unconfirmed)
            self.state.settle(key, "pending", message=None)
        try:
            if name == "compact" and self.active_turn(target, thread):
                raise Conflict("Wait for this turn to finish before compacting.")
            async with self.remote(target) as remote:
                if name in ("fork", "compact"):
                    await configure_tools(self.state, target, remote)
                result = await target.connector.command(remote, thread, name, text, key)
        except (Conflict, ConnectorError, ssh.SshError) as error:
            uncertain = isinstance(error, ConnectorError) and error.status >= 500
            self.state.settle(key, "uncertain" if uncertain else "rejected", message=str(error))
            raise
        except (
            Disconnected,
            httpx.TransportError,
            OSError,
            KeyError,
            TypeError,
            ValueError,
        ) as error:
            self.state.settle(key, "uncertain", message=unconfirmed)
            raise Disconnected(unconfirmed) from error
        if branch := result.get("thread"):
            branch["target"] = str(target.id)
            source = self.state.settings(target.id, thread)
            choices = {k: source[k] for k in ("model", "effort") if source.get(k)}
            if choices:
                branch.update(self.state.change_settings(target.id, branch["id"], choices))
        self.state.settle(key, "completed", result=result)
        return result

    async def create(
        self, target: Target, key: UUID, workspace: str, label: str, model=None, effort=None
    ):
        if target.peer:
            result = await self.link(target).request(
                "create", key=str(key), workspace=workspace, title=label, model=model, effort=effort
            )
            if result.get("thread"):
                result["thread"]["target"] = str(target.id)
            return result
        payload = [workspace, label, model, effort]
        previous, fresh = self.state.reserve(target.id, key, "create", payload)
        if not fresh and (
            previous["state"] not in ("pending", "uncertain") or not target.connector.retry_create
        ):
            return self.recover(key, previous)
        try:
            canonical = await target.connector.workspace(target, workspace)
            async with self.remote(target) as remote:
                await configure_tools(self.state, target, remote)
                native = await target.connector.create(remote, canonical, label, key, model)
        except (ConnectorError, Conflict, ValueError, ssh.SshError) as error:
            if isinstance(error, ConnectorError) and error.status >= 500:
                return self.state.settle(key, "uncertain", message=str(error))
            return self.state.settle(key, "rejected", message=str(error))
        except Disconnected, httpx.TransportError, OSError, TimeoutError, KeyError:
            return self.state.settle(
                key, "uncertain", message="The remote creation was not confirmed."
            )
        thread = {**native, "target": str(target.id)}
        if model or effort:
            preferences = self.state.change_settings(
                target.id, native["id"], {"model": model, "effort": effort}
            )
            thread.update(preferences)
        return self.state.settle(key, "completed", thread=thread)

    @staticmethod
    def recover(key, record):
        if record["state"] == "pending":
            return {
                "state": "uncertain",
                "message": f"Operation {key} may have reached the remote runtime.",
            }
        return record

    async def upload(self, target, thread, digest, stream):
        if target.peer:
            data = bytearray()
            async for chunk in stream:
                if len(data) + len(chunk) > MAX_ATTACHMENT_BYTES:
                    raise ValueError("Attachments must be at most 20 MB.")
                data.extend(chunk)
            return await self.link(target).request(
                "upload", thread=thread, digest=digest, content=base64.b64encode(data).decode()
            )
        await self.files.put(target, thread, digest, stream)

    async def send(
        self, target: Target, thread: str, key: UUID, text: str, model, effort, attachments=()
    ):
        if not text.strip() and not attachments:
            raise ValueError("Enter a message or attach a file.")
        # Serialize admission, not execution. A second client may send before
        # the first has received a provider turn ID, or while it stages files.
        lock = self.send_locks.setdefault((target.id, thread), asyncio.Lock())
        async with lock:
            return await self.submit(target, thread, key, text, model, effort, attachments, lock)

    async def submit(self, target, thread, key, text, model, effort, attachments, lock):
        settings = self.state.settings(target.id, thread)
        model = model or settings.get("model")
        effort = effort or settings.get("effort")
        payload = [thread, text, model, effort]
        if attachments:
            payload.append([attachment.model_dump() for attachment in attachments])
        scope = (target.id, thread)
        active = self.turns.get(scope)
        previous, fresh = self.state.reserve(target.id, key, "send", payload)
        if not fresh:
            result = await self.reconcile(key, previous)
            return self.send_result(result)
        if target.peer:
            try:
                result = await self.link(target).request(
                    "send",
                    thread=thread,
                    key=str(key),
                    text=text,
                    model=model,
                    effort=effort,
                    attachments=[item.model_dump() for item in attachments],
                )
                self.state.settle(key, **result)
                return result
            except NotSent as error:
                return self.send_result(self.state.settle(key, "rejected", message=str(error)))
            except Disconnected:
                pending = self.state.settle(
                    key, "uncertain", message="Checking delivery with the host."
                )
                try:
                    return self.send_result(await self.reconcile(key, pending))
                except Disconnected:
                    return self.send_result(pending)
        try:
            inputs = self.files.bind(target, thread, attachments)
        except ValueError as error:
            return self.send_result(self.state.settle(key, "rejected", message=str(error)))
        staged = None
        if active and active["state"] in ("pending", "queued", "running"):
            if not target.connector.steer:
                return self.send_result(
                    self.state.settle(
                        key, "rejected", message="Wait for the current turn to finish."
                    )
                )
            await active["ready"].wait()
            if active["state"] in ("queued", "running"):
                staged = await self.follow_up(target, thread, active, key, text, inputs)
                if staged is None:
                    return self.send_result(self.state.commands[str(key)])
        turn = self.turns[scope] = {
            "key": key,
            "started_at_ms": int(datetime.fromisoformat(previous["created_at"]).timestamp() * 1000),
            "text": text,
            "state": "pending",
            "reply": "",
            "decisions": {},
            "ready": asyncio.Event(),
            "lock": lock,
            "followups": [],
            "waiting": {},
        }
        job = asyncio.create_task(
            self.run_turn(target, thread, turn, model, effort, inputs, staged)
        )
        self.jobs.add(job)
        job.add_done_callback(self.jobs.discard)
        await turn["ready"].wait()
        return self.send_result(self.state.commands[str(key)])

    @staticmethod
    def send_result(record):
        return {name: record[name] for name in ("state", "turn_id", "message") if name in record}

    async def follow_up(self, target, thread, turn, key, text, inputs):
        try:
            files = await self.stage_inputs(target, key, inputs)
            if turn["state"] not in ("running", "queued"):
                return files
            # Delivery can be reported on the event stream before the RPC returns.
            queue_input(turn, key, text, files)
            accepted = await target.connector.steer(turn["remote"], thread, turn, key, text, files)
            if accepted is None:
                # Only an explicit refusal because work ended permits a new start.
                return files
            turn["followups"].append(key)
            self.state.settle(key, "running", turn_id=accepted)
        except (ConnectorError, ValueError, Conflict, ssh.SshError) as error:
            uncertain = isinstance(error, ConnectorError) and error.status >= 500
            self.state.settle(key, "uncertain" if uncertain else "rejected", message=str(error))
            await self.release_inputs(target, key)
        except Disconnected, httpx.TransportError, OSError, TimeoutError, KeyError, TypeError:
            self.state.settle(key, "uncertain", message="The tool did not confirm the message.")
        finally:
            if key not in turn["followups"]:
                turn["waiting"].pop(key, None)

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
        if target.peer:
            result = await self.link(target).request("receipt", thread=thread, key=str(key))
            return self.state.settle(key, **result)
        if self.active_turn(target, thread):
            return record
        try:
            async with self.remote(target) as remote:
                outcome = await target.connector.find_turn(remote, thread, key)
        except (
            ssh.SshError,
            Disconnected,
            ConnectorError,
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
        files = await target.connector.stage(self.files, target, inputs)
        if files:
            self.state.settle(key, "pending", attachment_directory=str(files[0][0].parent))
        return files

    async def release_inputs(self, target, key):
        record = self.state.commands[str(key)]
        path = record.get("attachment_directory")
        if not path or record["state"] not in ("completed", "failed", "interrupted", "rejected"):
            return
        try:
            if not await target.connector.release(self.files, target, path):
                return
        except ssh.SshError, OSError:
            return
        record = self.state.commands[str(key)]
        self.state.settle(key, record["state"], attachment_directory=None)

    async def run_turn(self, target, thread, turn, model, effort, inputs, staged=None):
        key = turn["key"]

        async def stage():
            if staged is not None:
                return staged
            return await self.stage_inputs(target, key, inputs)

        def record(status, **details):
            turn["state"] = status
            if "turn_id" in details:
                turn["turn_id"] = details["turn_id"]
            self.state.settle(key, status, **details)
            turn["ready"].set()

        try:
            async with self.remote(target) as remote:
                await configure_tools(self.state, target, remote, thread)
                turn["remote"] = remote
                try:
                    await target.connector.run(remote, thread, turn, model, effort, stage, record)
                finally:
                    # Let an in-flight follow-up receive its own acknowledgement.
                    if turn["ready"].is_set():
                        async with turn["lock"]:
                            turn.pop("remote", None)
        except (ConnectorError, Conflict, ssh.SshError) as error:
            uncertain = (
                turn.get("turn_id") or isinstance(error, ConnectorError) and error.status >= 500
            )
            record("uncertain" if uncertain else "rejected", message=str(error))
        except (
            Disconnected,
            httpx.TransportError,
            OSError,
            TimeoutError,
            KeyError,
            TypeError,
            ValueError,
        ):
            record("uncertain", message="The coding tool did not confirm the turn outcome.")
        finally:
            turn["ready"].set()
            if self.active_turn(target, thread) is turn:
                self.turns.pop((target.id, thread))
            for followup in turn["followups"]:
                self.state.settle(
                    followup,
                    turn["state"],
                    output_entry_id=self.state.commands[str(key)].get("output_entry_id"),
                )
                await self.release_inputs(target, followup)
            await self.release_inputs(target, key)

    def active_turn(self, target: Target, thread: str):
        return self.turns.get((target.id, thread))

    @staticmethod
    def live_input(target, turn):
        observed = turn.get("observed")
        return {
            "actions": ["send"] if target.connector.steer else [],
            "queued_message": next(iter(turn.get("waiting", {}).values()), None),
            "input_revision": turn.get("input_revision"),
            "observed_revision": observed.revision if observed else None,
            "waiting_for_input": observed.waiting_for_input if observed else False,
        }

    async def observed_turn(self, target: Target, thread: str) -> ObservedTurn | None:
        if not target.connector.observe or self.active_turn(target, thread):
            return None
        scope = (target.id, thread)
        if scope not in self.watches:
            watch = self.watches[scope] = ThreadWatch()
            job = asyncio.create_task(self.watch(target, thread, watch))
            self.jobs.add(job)
            job.add_done_callback(self.jobs.discard)
        observed = await self.watches[scope].read()
        return None if self.active_turn(target, thread) else observed

    async def activity(self, target, thread):
        if target.peer:
            return await self.link(target).request("activity", thread=thread)
        observed = await self.observed_turn(target, thread)
        if observed:
            return {
                "state": "running",
                "observed_revision": observed.revision,
                "started_at_ms": observed.started_at_ms,
                "waiting_for_input": observed.waiting_for_input,
                "reply": "",
                "actions": ["send"] if observed.steerable_id else [],
                "decisions": [],
            }
        turn = self.active_turn(target, thread)
        if turn is None:
            return {"state": "idle", "reply": "", "decisions": [], "actions": ["send"]}
        return {
            "state": turn["state"],
            "request_id": str(turn["key"]),
            "turn_id": turn.get("turn_id"),
            "started_at_ms": turn["started_at_ms"],
            "reply": turn["reply"],
            "context": turn.get("context"),
            **self.live_input(target, turn),
            "decisions": [
                {"id": decision["id"], "prompt": decision["prompt"], "kind": decision.get("kind")}
                for decision in turn["decisions"].values()
                if not decision.get("submitting")
            ],
        }

    async def watch(self, target, thread, watch):
        scope = (target.id, thread)
        try:
            async with self.remote(target) as remote:
                while True:
                    saved = self.state.active_targets.get(target.id)
                    if not saved or (target.session_id and saved.session_id != target.session_id):
                        raise Conflict("The connection changed. Reopen the thread.")
                    turn = await target.connector.observe(remote, thread)
                    watch.last = turn
                    watch.refresh_at = monotonic() + (1 if turn else 4)
                    watch.result.set_result(turn)
                    try:
                        async with asyncio.timeout(8):
                            await watch.request.wait()
                    except TimeoutError:
                        break
                    watch.request.clear()
                # Don't leave an expiring connection available during SSH teardown.
                self.watches.pop(scope, None)
        except (
            Conflict,
            ConnectorError,
            Disconnected,
            ssh.SshError,
            httpx.TransportError,
            OSError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            if not watch.result.done():
                watch.result.set_exception(error)
        finally:
            if self.watches.get(scope) is watch:
                self.watches.pop(scope)
            if not watch.result.done():
                watch.result.cancel()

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
        if target.peer:
            return await self.link(target).request(
                "control",
                thread=thread,
                turn_id=turn_id,
                key=str(key),
                action_name=action,
                text=text,
                request_id=request_id,
                choice=choice,
            )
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
                decision["submitting"] = True
                delivered = await target.connector.answer(remote, thread, turn_id, decision, choice)
                active["decisions"].pop(request_id, None)
                if not delivered:
                    return self.state.settle(key, "target_finished")
            elif action in target.connector.actions:
                await target.connector.control(remote, thread, turn_id, key, action, text)
            else:
                return self.state.settle(key, "unsupported")
        except (ConnectorError, ValueError) as error:
            if decision is not None:
                decision["submitting"] = False
            return self.state.settle(key, "rejected", message=str(error))
        except Disconnected, httpx.TransportError, OSError, TimeoutError:
            return self.state.settle(
                key, "uncertain", message="The remote control outcome is unknown."
            )
        return self.state.settle(key, "delivered")
