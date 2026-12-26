"""Authenticated, account-specific operations over a single local or SSH process."""

import asyncio
import json
import shlex
import sys
from pathlib import Path

from .. import ssh
from ..state import Conflict, Target
from . import host_reader


async def request(target: Target, action: str, **fields) -> dict:
    if target.peer or target.transport == "paired" or target.provider not in ("codex", "opencode"):
        raise Conflict("Manage tools directly on the session host.")
    if not target.session_id:
        raise Conflict("Reconnect this session before managing tools.")
    script = Path(host_reader.__file__).read_text()
    args = ["-I", "-S", "-c", script, target.provider]
    command = [sys.executable, *args]
    if target.ssh_alias:
        command = [
            "ssh",
            *ssh._OPTIONS,
            "--",
            ssh.validate_alias(target.ssh_alias),
            shlex.join(["python3", *args]),
        ]
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(20):
            identity = json.loads(await process.stdout.readline())
            if identity != [target.account, target.hostname, str(target.session_id)]:
                raise Conflict("This connection now reaches a different session.")
            data = json.dumps({"action": action, **fields}).encode()
            output, _ = await process.communicate(data)
            if process.returncode:
                raise ssh.SshError("Jet could not update tools on this host.")
            return json.loads(output)
    except (ValueError, TimeoutError, ConnectionError) as error:
        raise ssh.SshError("Could not verify the Jet tool host. Check the connection.") from error
    finally:
        await ssh.terminate(process)
