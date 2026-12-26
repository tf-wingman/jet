"""An interactive, controlling PTY for one local or SSH workspace."""

import asyncio
import errno
import json
import os
import pty
import pwd
import shlex
import sys
import termios
from contextlib import asynccontextmanager

from fastapi import WebSocket

from . import ssh
from .state import Conflict, Target

# Give the new session a controlling terminal without preexec_fn in the threaded service.
_EXEC = """
import fcntl, os, sys, termios
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
os.execvp(sys.argv[1], sys.argv[1:])
"""


def shell(target: Target, workspace: str):
    if target.peer or target.transport == "paired" or not target.session_id:
        raise Conflict("Open the terminal directly on the session host.")
    if not workspace.startswith("/") or any(ord(c) < 32 for c in workspace):
        raise ValueError("The thread must have an absolute workspace.")
    if target.transport == "local":
        executable = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell or "/bin/sh"
        return [executable, "-i"], workspace
    # Recheck identity inside the exact SSH connection that will run the shell.
    command = f"""
test "$(id -un)" = {shlex.quote(target.account)} &&
test "$(uname -n)" = {shlex.quote(target.hostname)} &&
test "$(cat "$HOME/.local/state/jet/session-ids"/{shlex.quote(target.provider)})" = {target.session_id} &&
cd {shlex.quote(workspace)} &&
exec "${{SHELL:-/bin/sh}}" -i
exit 1
"""
    return ["ssh", "-tt", *ssh._OPTIONS[1:], "--", ssh.validate_alias(target.alias), command], None


class Terminal:
    def __init__(self, master):
        self.fd = master
        os.set_blocking(master, False)

    def resize(self, columns, rows):
        if any(type(n) is not int or not 1 <= n <= 1000 for n in (columns, rows)):
            raise ValueError("Invalid terminal dimensions.")
        termios.tcsetwinsize(self.fd, (rows, columns))

    async def wait(self, *, writing=False):
        loop = asyncio.get_running_loop()
        ready = asyncio.Event()
        register = loop.add_writer if writing else loop.add_reader
        remove = loop.remove_writer if writing else loop.remove_reader
        register(self.fd, ready.set)
        try:
            await ready.wait()
        finally:
            remove(self.fd)

    async def read(self):
        while True:
            try:
                return os.read(self.fd, 32768)
            except BlockingIOError:
                await self.wait()
            except OSError as error:
                if error.errno == errno.EIO:
                    return b""
                raise

    async def write(self, data):
        pending = memoryview(data)
        while pending:
            try:
                pending = pending[os.write(self.fd, pending) :]
            except BlockingIOError:
                await self.wait(writing=True)


@asynccontextmanager
async def open_terminal(target, workspace, columns=80, rows=24):
    argv, cwd = shell(target, workspace)
    master, slave = pty.openpty()
    process = None
    try:
        try:
            terminal = Terminal(master)
            terminal.resize(columns, rows)
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-S",
                "-c",
                _EXEC,
                *argv,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=cwd,
                env={**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor"},
                start_new_session=True,
            )
        finally:
            os.close(slave)
        yield terminal
    finally:
        os.close(master)
        if process:
            await ssh.terminate(process)


async def stream(socket: WebSocket, terminal: Terminal, authorized, stopping):
    """Binary frames carry raw terminal data. Only resize controls use JSON."""

    async def output():
        while data := await terminal.read():
            await socket.send_bytes(data)

    async def input_frames():
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if not authorized():
                return
            data = message.get("bytes")
            if data is not None and len(data) <= 65536:
                await terminal.write(data)
            elif (text := message.get("text")) and len(text) <= 128:
                control = json.loads(text)
                if not isinstance(control, dict) or control.get("type") != "resize":
                    raise ValueError("Invalid control.")
                terminal.resize(control.get("cols"), control.get("rows"))
            else:
                raise ValueError("Invalid terminal frame.")

    async def watch():
        while authorized() and not stopping.is_set():
            try:
                await asyncio.wait_for(stopping.wait(), 1)
            except TimeoutError:
                continue

    await socket.send_json({"type": "ready"})
    tasks = [asyncio.create_task(fn()) for fn in (output, input_frames, watch)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
