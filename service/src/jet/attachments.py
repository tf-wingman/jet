"""Stage uploads for one thread and copy them to its selected account."""

import asyncio
import hashlib
import os
import re
import shlex
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path
from uuid import UUID, uuid5

from pydantic import BaseModel, Field, field_validator

from . import ssh
from .state import Target

FILES_PER_TURN = 32
MAX_ATTACHMENT_BYTES = 20_000_000
REMOTE_DIRECTORY = re.compile(r"/tmp/jet-files\.[a-zA-Z0-9]+")


class Attachment(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    hash: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("filename")
    @classmethod
    def safe_name(cls, value):
        if value in (".", "..") or any(
            char in "/\\" or ord(char) < 32 or ord(char) == 127 for char in value
        ):
            raise ValueError("Choose a file with a valid filename.")
        return value


class Files:
    def __init__(self, state: Path):
        self.root = state / "attachments"

    def directory(self, target: UUID, thread: str):
        return self.root / str(uuid5(target, thread))

    async def put(self, target: Target, thread: str, digest: str, content: AsyncIterator[bytes]):
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("The file digest is invalid.")
        directory = self.directory(target.id, thread)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.mkdir(mode=0o700, exist_ok=True)
        size = 0
        computed = hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as staged:
            temporary = Path(staged.name)
            try:
                async for chunk in content:
                    size += len(chunk)
                    if size > MAX_ATTACHMENT_BYTES:
                        raise ValueError("Attachments must be at most 20 MB.")
                    computed.update(chunk)
                    staged.write(chunk)
                if not size or computed.hexdigest() != digest:
                    raise ValueError("The attachment bytes do not match the supplied digest.")
                staged.flush()
                os.fsync(staged.fileno())
                temporary.replace(directory / digest)
            finally:
                temporary.unlink(missing_ok=True)

    def bind(self, target: Target, thread: str, attachments: list[Attachment]):
        if len(attachments) > FILES_PER_TURN:
            raise ValueError("A turn can include up to 32 attachments.")
        directory = self.directory(target.id, thread)
        inputs = []
        for attachment in attachments:
            source = directory / attachment.hash
            if not source.is_file():
                raise ValueError(f"Stage {attachment.filename} for this thread before sending.")
            inputs.append((source, attachment))
        return inputs

    async def local(self, inputs):
        if not inputs:
            return []
        directory = Path(tempfile.mkdtemp(prefix="turn-", dir=self.root))
        copied = []
        try:
            for index, (source, attachment) in enumerate(inputs, 1):
                destination = directory / f"{index}-{attachment.filename}"
                await asyncio.to_thread(shutil.copyfile, source, destination)
                copied.append((destination, attachment.filename))
        except (OSError, asyncio.CancelledError):
            await self.remove_local(str(directory))
            raise
        return copied

    async def remove_local(self, directory: str):
        path = Path(directory)
        if path.parent != self.root or not path.name.startswith("turn-"):
            return False
        await asyncio.to_thread(shutil.rmtree, path)
        return True

    async def remote(self, target: Target, inputs):
        if not inputs:
            return []
        directory = (await ssh.command(target.alias, "mktemp -d /tmp/jet-files.XXXXXXXX")).strip()
        if not REMOTE_DIRECTORY.fullmatch(directory):
            raise ssh.SshError("The SSH host did not provide a private attachment directory.")
        prefix = Path(directory)
        copied = []
        try:
            for index, (source, attachment) in enumerate(inputs):
                destination = prefix / f"{index + 1}-{attachment.filename}"
                await sftp_put(target.alias, source, destination)
                output = await ssh.command(
                    target.alias, f"sha256sum --zero -- {shlex.quote(str(destination))}"
                )
                if output.split(" ", 1)[0] != attachment.hash:
                    raise ssh.SshError("An attachment did not match its digest on the remote host.")
                copied.append((destination, attachment.filename))
        except ssh.SshError, OSError:
            with suppress(ssh.SshError, OSError):
                await self.remove_remote(target, directory)
            raise
        return copied

    @staticmethod
    async def remove_remote(target: Target, directory: str):
        if REMOTE_DIRECTORY.fullmatch(directory):
            identity = (await ssh.command(target.alias, "id -un && uname -n")).strip().splitlines()
            if identity == [target.account, target.hostname]:
                await ssh.command(target.alias, f"rm -rf -- {shlex.quote(directory)}")
                return True
        return False


def sftp_argument(path: Path):
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def describe_attachments(files):
    paths = "\n".join(f"{name}: {path}" for path, name in files)
    return f"Files attached to this message on the selected host:\n{paths}"


async def sftp_put(alias: str, local: Path, remote: Path):
    process = await asyncio.create_subprocess_exec(
        "sftp",
        "-q",
        "-b",
        "-",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "ControlPath=none",
        "-o",
        "ForwardAgent=no",
        "--",
        ssh.validate_alias(alias),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        command = f"put {sftp_argument(local)} {sftp_argument(remote)}\n"
        async with asyncio.timeout(90):
            _, stderr = await process.communicate(command.encode())
        if process.returncode:
            detail = stderr.decode(errors="replace").strip()[-500:]
            raise ssh.SshError(detail or "SFTP did not confirm the attachment upload.")
    except TimeoutError as error:
        raise ssh.SshError("The remote file upload timed out.") from error
    finally:
        await ssh.terminate(process)
