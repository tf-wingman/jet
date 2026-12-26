"""Codex app-server locally or over SSH, with independent read and write lifecycles."""

import asyncio
import json
import shlex
from contextlib import asynccontextmanager, nullcontext, suppress
from itertools import count
from pathlib import PurePosixPath
from time import time

from websockets.asyncio.client import unix_connect
from websockets.exceptions import ConnectionClosed

from ... import ssh
from ...attachments import describe_attachments
from ..base import ConnectorError, Disconnected

_THREAD_SOURCES = ["cli", "vscode", "exec", "appServer"]


class CodexError(ConnectorError):
    """A request was explicitly rejected by app-server."""

    def __init__(self, error: dict):
        self.code = error.get("code")
        super().__init__(error.get("message", "Codex rejected the request."))


class CodexDisconnected(Disconnected):
    """A remote effect may have occurred before the connection failed."""


class Codex:
    def __init__(self, socket, alias=None):
        self.socket = socket
        self.jet_tools = {}
        self.alias = alias
        self.ids = count(1)
        self.pending = {}
        self.notifications = asyncio.Queue(maxsize=1024)
        self.closed = asyncio.Event()

    @classmethod
    @asynccontextmanager
    async def connect(cls, alias: str | None):
        daemon = json.loads(
            await ssh.tool_command(alias, ("codex", "app-server", "daemon", "version"))
        )
        path = daemon.get("socketPath")
        if daemon.get("status") != "running" or not path:
            raise ssh.SshError("The selected host's Codex app-server daemon is stopped.")
        async with (
            ssh.forward(alias, path) if alias is not None else nullcontext(path) as local,
            unix_connect(
                local,
                uri="ws://localhost",
                open_timeout=8,
                max_size=16 * 1024 * 1024,
                proxy=None,
            ) as socket,
        ):
            client = cls(socket, alias)
            client.version = daemon["appServerVersion"]
            reader = asyncio.create_task(client.receive())
            try:
                await client.call(
                    "initialize",
                    {"clientInfo": {"name": "jet", "version": "0.1.0"}},
                )
                await client.send({"method": "initialized"})
                yield client
            finally:
                reader.cancel()
                with suppress(asyncio.CancelledError):
                    await reader

    async def receive(self):
        try:
            async for data in self.socket:
                frame = json.loads(data)
                if "method" in frame:
                    if self.notifications.full():
                        await self.socket.close(code=1013, reason="Event buffer overflow")
                        break
                    self.notifications.put_nowait(frame)
                else:
                    future = self.pending.get(frame.get("id"))
                    if future is not None and not future.done():
                        if "error" in frame:
                            future.set_exception(CodexError(frame["error"]))
                        else:
                            future.set_result(frame.get("result"))
        finally:
            self.closed.set()
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(CodexDisconnected("The Codex connection closed."))

    async def send(self, frame: dict):
        try:
            await self.socket.send(json.dumps(frame))
        except ConnectionClosed as error:
            raise CodexDisconnected("The Codex connection closed.") from error

    async def call(self, method: str, params: dict, *, timeout: float = 20):
        request_id = next(self.ids)
        future = self.pending[request_id] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(timeout):
                await self.send({"id": request_id, "method": method, "params": params})
                return await future
        except TimeoutError as error:
            raise CodexDisconnected(f"Codex did not confirm {method}.") from error
        finally:
            self.pending.pop(request_id, None)
            future.cancel()

    async def list_threads(self, cursor=None, *, archived=False, limit=50):
        return await self.call(
            "thread/list",
            {
                "sourceKinds": _THREAD_SOURCES,
                "sortKey": "updated_at",
                "cursor": cursor,
                "archived": archived,
                "limit": limit,
            },
        )

    async def read_thread(self, thread_id: str):
        result = await self.call("thread/read", {"threadId": thread_id, "includeTurns": False})
        return self.check_thread(result, thread_id)

    async def list_turns(self, thread_id: str, cursor=None, *, limit=25, view="full"):
        return await self.call(
            "thread/turns/list",
            {"threadId": thread_id, "cursor": cursor, "itemsView": view, "limit": limit},
        )

    async def writing_rollout(self, thread):
        return thread["id"] in await self.rollout_writers([thread])

    async def rollout_writers(self, threads):
        """One host-side metadata check per page, without opening any rollouts."""
        paths = {}
        for thread in threads:
            path = PurePosixPath(thread.get("path") or "")
            if (
                path.is_absolute()
                and ".." not in path.parts
                and "\n" not in str(path)
                and path.name.startswith("rollout-")
                and path.name.endswith(f"-{thread['id']}.jsonl")
            ):
                paths[str(path)] = thread
        if not paths:
            return set()
        result = await ssh.command(
            self.alias,
            f"set -- {shlex.join(paths)}; "
            "if command -v lsof >/dev/null 2>&1; then "
            'lsof -nP -Fan -- "$@" 2>/dev/null || true; '
            "elif command -v fuser >/dev/null 2>&1; then "
            'for file do if fuser -s "$file" 2>/dev/null; then printf "aw\\nn%s\\n" "$file"; fi; done; '
            "else echo unknown; fi",
        )
        if result.strip() == "unknown":
            return {
                row["id"]
                for row in paths.values()
                if abs(time() - (row.get("updatedAt") or 0)) < 120
            }
        writers = set()
        writing = False
        for line in result.splitlines():
            if line.startswith(("p", "f", "a")):
                writing = line in ("aw", "au")
            elif writing and line.startswith("n") and line[1:] in paths:
                writers.add(paths[line[1:]]["id"])
        return writers

    async def create(self, cwd: str, label: str, model: str | None):
        params = {"cwd": cwd, "ephemeral": False}
        if self.jet_tools:
            params["config"] = self.jet_tools
        if model:
            params["model"] = model
        result = await self.call("thread/start", params)
        thread = result["thread"]
        if thread["cwd"] != cwd:
            raise CodexDisconnected("Codex created a thread in a different directory.")
        if label:
            try:
                await self.rename(thread["id"], label)
            except CodexError, CodexDisconnected:
                # The thread already exists. Return its ID so a title failure cannot duplicate it.
                return thread
            thread["name"] = label
        return thread

    async def rename(self, thread_id: str, label: str):
        return await self.call("thread/name/set", {"threadId": thread_id, "name": label})

    async def resume(self, thread_id: str, cwd: str):
        params = {"threadId": thread_id, "excludeTurns": True}
        if self.jet_tools:
            # Already loaded threads keep their running config. Never unload native work.
            params["config"] = self.jet_tools
        result = await self.call("thread/resume", params)
        return self.check_thread(result, thread_id, cwd)

    @staticmethod
    def user_input(text, attachments):
        items = [{"type": "text", "text": text, "text_elements": []}] if text else []
        if attachments:
            items.append(
                {
                    "type": "text",
                    "text": describe_attachments(attachments),
                    "text_elements": [],
                }
            )
        return items

    async def start(
        self, thread_id: str, text: str, key: str, *, model=None, effort=None, attachments=()
    ):
        params = {
            "threadId": thread_id,
            "input": self.user_input(text, attachments),
            "clientUserMessageId": key,
        }
        if model:
            params["model"] = model
        if effort:
            params["effort"] = effort
        return await self.call("turn/start", params)

    async def interrupt(self, thread_id: str, turn_id: str):
        return await self.call("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})

    async def ask_side(self, thread_id, text, key):
        """Wait only for the temporary fork. Never resume or steer its parent."""
        turn = (await self.start(thread_id, text, key))["turn"]["id"]
        answer = ""
        try:
            async with asyncio.timeout(100):
                while True:
                    if self.closed.is_set() and self.notifications.empty():
                        raise CodexDisconnected("The side conversation closed.")
                    try:
                        frame = await asyncio.wait_for(self.notifications.get(), timeout=2)
                    except TimeoutError:
                        continue
                    params = frame.get("params", {})
                    if params.get("threadId") != thread_id:
                        continue
                    if (params.get("turnId") or params.get("turn", {}).get("id")) != turn:
                        continue
                    method = frame["method"]
                    if method == "item/agentMessage/delta":
                        answer = (answer + params["delta"])[-131072:]
                    elif method == "item/completed" and params["item"]["type"] == "agentMessage":
                        answer = params["item"]["text"]
                    elif method == "turn/completed":
                        if params["turn"]["status"] != "completed":
                            raise CodexError({"message": "The side question did not complete."})
                        return answer
                    elif "id" in frame:
                        raise CodexError({"message": "A side question cannot approve a tool call."})
        except TimeoutError, asyncio.CancelledError, CodexError:
            with suppress(CodexError, CodexDisconnected):
                await self.interrupt(thread_id, turn)
            raise

    async def steer(self, thread_id: str, turn_id: str, text: str, key: str, *, attachments=()):
        result = await self.call(
            "turn/steer",
            {
                "threadId": thread_id,
                "expectedTurnId": turn_id,
                "input": self.user_input(text, attachments),
                "clientUserMessageId": key,
            },
        )
        if result.get("turnId") != turn_id:
            raise CodexDisconnected("Codex did not confirm the expected turn.")
        return result

    @staticmethod
    def check_thread(result: dict, thread_id: str, cwd: str | None = None):
        thread = result["thread"]
        if thread.get("id") != thread_id or (cwd is not None and thread.get("cwd") != cwd):
            raise CodexDisconnected("Codex returned a different thread or workspace.")
        return thread
