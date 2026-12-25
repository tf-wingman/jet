"""Host commands and forwarding. Only an explicit local transport passes alias=None."""

import asyncio
import json
import re
import shlex
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

_ALIAS = re.compile(r"(?:(?:[a-zA-Z0-9_.][a-zA-Z0-9_.-]*)@)?[a-zA-Z0-9][a-zA-Z0-9_.-]*")
_OPTIONS = (
    "-T",
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "ConnectTimeout=8",
    "-o",
    "ServerAliveInterval=15",
    "-o",
    "ServerAliveCountMax=2",
    "-o",
    "ClearAllForwardings=yes",
    "-o",
    "ControlMaster=no",
    "-o",
    "ControlPath=none",
    "-o",
    "ForwardAgent=no",
    "-o",
    "PermitLocalCommand=no",
    "-o",
    "RemoteCommand=none",
)


class SshError(RuntimeError):
    pass


def validate_alias(alias: str) -> str:
    if not _ALIAS.fullmatch(alias):
        raise ValueError("Enter a host or user@host from OpenSSH configuration.")
    return alias


async def terminate(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    try:
        process.terminate()
        async with asyncio.timeout(2):
            await process.wait()
    except ProcessLookupError:
        await process.wait()
    except TimeoutError:
        process.kill()
        await process.wait()


async def command(alias: str | None, fixed_command: str) -> str:
    """Run a fixed probe or a command assembled from separately shell-quoted arguments."""
    transport = ("sh", "-c") if alias is None else ("ssh", *_OPTIONS, "--", validate_alias(alias))
    process = await asyncio.create_subprocess_exec(
        *transport,
        fixed_command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(15):
            stdout, stderr = await process.communicate()
        if process.returncode:
            detail = stderr.decode(errors="replace").strip()[-500:]
            raise SshError(detail or f"host command exited with code {process.returncode}")
        return stdout.decode()
    except TimeoutError as error:
        raise SshError("The host command did not respond.") from error
    finally:
        await terminate(process)


async def reader(alias, module, *args):
    """Run a bundled, standard-library-only reader where the workspace lives."""
    if alias is None:
        return await asyncio.to_thread(module.read, *args)
    script = Path(module.__file__).read_text()
    output = await command(alias, shlex.join(["python3", "-I", "-S", "-c", script, *args]))
    try:
        return json.loads(output)
    except ValueError as error:
        raise SshError("The host returned an invalid response.") from error


async def tool_command(alias: str | None, argv: tuple[str, ...]) -> str:
    """Use the account's login environment only for tools missing from PATH."""
    invocation = shlex.join(argv)
    # Test availability before running anything. Retrying a failed start could
    # launch the runtime twice. Keep login banners out of machine-readable output.
    login = shlex.quote(f"{invocation} >&3 3>&-")
    return await command(
        alias,
        f"command -v {shlex.quote(argv[0])} >/dev/null 2>&1 || "
        f'exec "${{SHELL:-/bin/sh}}" -lc {login} 3>&1 >/dev/null; '
        f"{invocation}",
    )


async def session_identity(
    alias: str | None, provider: str, seed: UUID | None, expected: tuple[str, str] | None = None
):
    """The account on the host owns the ID. An SSH alias is only an address."""
    name = shlex.quote(provider)
    # Link a complete file into place without overwriting a concurrent enrollment.
    register = ""
    if seed:
        # A legacy SSH alias can now point at a different account. Verify in the
        # same shell that installs the ID so we never enroll that destination.
        if expected:
            account, host = map(shlex.quote, expected)
            register = f"""
            if [ "$account" != {account} ] || [ "$hostname" != {host} ]; then
                echo 'This connection now resolves to a different account or host.' >&2
                exit 1
            fi"""
        register += f"""
        if [ ! -f "$file" ]; then
            umask 077
            mkdir -p "$dir" || exit 1
            tmp=$(mktemp "$dir/.new.XXXXXXXX") || exit 1
            printf '%s\\n' '{seed}' > "$tmp" && ln "$tmp" "$file" 2>/dev/null
            rm -f "$tmp"
        fi"""
    result = await command(
        alias,
        f"""dir="$HOME/.local/state/jet/session-ids"
        file="$dir"/{name}
        account=$(id -un) && hostname=$(uname -n) || exit 1
        {register}
        printf '%s\\n' "$account" "$hostname"
        if [ -f "$file" ]; then cat "$file"; fi""",
    )
    try:
        account, hostname, value = result.strip().splitlines()
        return account, hostname, UUID(value)
    except ValueError as error:
        raise SshError("The session ID is missing or invalid on this host.") from error


async def workspace(alias: str | None, path: str) -> str:
    if not path.startswith("/") or any(ord(char) < 32 for char in path):
        raise ValueError("Enter an absolute directory on the selected host.")
    resolved = await command(alias, f"cd {shlex.quote(path)} && pwd -P")
    directory = resolved.rstrip("\n")
    if not directory.startswith("/") or "\n" in directory:
        raise SshError("The host returned an invalid workspace.")
    return directory


@asynccontextmanager
async def forward(alias: str, destination: str):
    """Forward a private local Unix socket to a verified remote socket or loopback port."""
    if not (
        destination.startswith("/")
        and ":" not in destination
        and "\n" not in destination
        or re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", destination)
    ):
        raise ValueError("A remote Unix socket or loopback port is required.")
    validate_alias(alias)
    with TemporaryDirectory(prefix="jet-") as directory:
        path = Path(directory) / "ssh.sock"
        control = Path(directory) / "master.sock"
        options = tuple(
            f"ControlPath={control}"
            if item == "ControlPath=none"
            else "ControlMaster=yes"
            if item == "ControlMaster=no"
            else item
            for item in _OPTIONS
        )
        process = await asyncio.create_subprocess_exec(
            "ssh",
            *options,
            "-N",
            "-o",
            "ControlPersist=no",
            "--",
            alias,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            try:
                async with asyncio.timeout(10):
                    while not control.exists():
                        if process.returncode is not None:
                            stderr = await process.stderr.read()
                            raise SshError(stderr.decode(errors="replace").strip()[-500:])
                        await asyncio.sleep(0.04)
                    await add_forward(alias, control, path, destination)
            except TimeoutError as error:
                raise SshError("The SSH forwarding socket did not become available.") from error
            yield path
        finally:
            await terminate(process)


async def add_forward(alias: str, control: Path, path: Path, destination: str):
    process = await asyncio.create_subprocess_exec(
        "ssh",
        "-S",
        str(control),
        "-O",
        "forward",
        "-L",
        f"{path}:{destination}",
        "--",
        alias,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await process.communicate()
        if process.returncode or not path.is_socket():
            detail = stderr.decode(errors="replace").strip()[-500:]
            raise SshError(detail or "OpenSSH could not set up the private forward.")
    finally:
        await terminate(process)
