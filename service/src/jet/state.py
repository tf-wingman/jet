"""Private Jet configuration and command journal."""

import fcntl
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .access import Peer, Share
from .ssh import validate_alias


class Conflict(RuntimeError):
    pass


Registration = Literal["enabled", "disabled", "detached"]


class ConnectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(default=None, min_length=1, max_length=100)
    registration: Registration | None = None


class SshSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=100)
    transport: Literal["ssh", "local"] = "ssh"
    alias: str = ""
    provider: str
    port: int | None = Field(default=None, ge=1, le=65535)
    password_file: Path | None = None

    @model_validator(mode="after")
    def check_connector(self):
        if self.transport == "local":
            if self.alias not in ("", "localhost"):
                raise ValueError("A local connection cannot specify an SSH host.")
            self.alias = "localhost"
        elif self.transport == "ssh":
            validate_alias(self.alias)
        adapter = self.connector
        if adapter.default_port is None:
            self.port = None
        elif self.port is None:
            self.port = adapter.default_port
        if not adapter.password_required:
            self.password_file = None
        return self

    @property
    def ssh_alias(self) -> str | None:
        return self.alias if self.transport == "ssh" else None

    @property
    def connector(self):
        from .connectors import connector

        return connector(self.provider)

    def password(self):
        if self.password_file is None:
            raise ValueError("Select a private file containing the coding tool password.")
        with self.password_file.open("r", encoding="utf-8") as stream:
            mode = os.fstat(stream.fileno())
            if mode.st_uid != os.getuid() or mode.st_mode & 0o077:
                raise ValueError("The password file must be private to this user.")
            value = stream.read(8193).rstrip("\r\n")
        if not value or len(value) > 8192:
            raise ValueError("The coding tool password is empty or too large.")
        return value


class Target(SshSettings):
    # Keep the local handle for old links, drafts and command receipts.
    id: UUID
    transport: Literal["ssh", "local", "paired"] = "ssh"
    session_id: UUID | None = None
    ssh_host: str | None = None
    peer: Peer | None = Field(default=None, repr=False)
    share: Share | None = Field(default=None, repr=False)
    account: str
    hostname: str
    version: str
    registration: Registration = "enabled"

    @property
    def direct(self) -> bool:
        """A paired device can use an SSH route without owning a host login."""
        return self.session_id is not None and self.peer is None and self.transport != "paired"

    def public(self, active=None):
        servers = self.peer.servers if self.peer else self.share.servers if self.share else []
        alias = self.peer.ssh_alias if self.peer else self.ssh_host or self.ssh_alias
        routes = ["local"] if self.transport != "ssh" else []
        if alias:
            routes.append("ssh")
        return {
            **self.model_dump(mode="json", exclude={"password_file", "peer", "share"}),
            "session_id": str(self.session_id or self.id),
            "direct": self.direct,
            "routes": routes + servers,
            "servers": servers,
            "ssh_host": alias,
            "active_route": active if self.peer else self.transport,
            "connector": self.connector.describe(),
        }


def data_directory(variable, default):
    override = os.environ.get(variable)
    return (Path(override) if override else Path.home() / default) / "jet"


class State:
    def __init__(self, config: Path, state: Path):
        self.connections_file = config / "connections.json"
        self.journal_file = state / "commands.json"
        self.threads_file = state / "threads.json"
        self.listings_file = state / "thread-listings.json"
        self.settings_file = state / "thread-settings.json"
        self.targets = {
            UUID(key): Target.model_validate(value)
            for key, value in self.read(self.connections_file).items()
        }
        self.commands = self.read(self.journal_file)
        self.threads = self.read(self.threads_file)
        self.listings = self.read(self.listings_file)
        self.thread_settings = self.read(self.settings_file)

    @staticmethod
    def read(path):
        try:
            return json.loads(path.read_text())
        except FileNotFoundError:
            return {}

    @staticmethod
    def save(path, data):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, filename = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(filename, path)
            descriptor = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            Path(filename).unlink(missing_ok=True)

    @classmethod
    @contextmanager
    def open(cls, config, state):
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(state / "service.lock", os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(fd, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("Another Jet process already owns this profile.") from error
            yield cls(config, state)

    def add(self, target: Target):
        for existing in self.targets.values():
            same_account = (
                target.account == existing.account
                and target.hostname == existing.hostname
                and target.provider == existing.provider
            )
            if existing.session_id and target.session_id:
                if existing.session_id != target.session_id:
                    if target.id == existing.id:
                        raise Conflict("This session ID is already in use.")
                    continue
                if not same_account:
                    raise Conflict("The session ID belongs to another host, account or tool.")
                if existing.registration == "detached":
                    return self.save_target(target.model_copy(update={"id": existing.id}))
                if target.peer:
                    if existing.transport == "local":
                        raise Conflict("This session is already available locally.")
                    if not target.peer.ssh_alias and existing.ssh_alias:
                        target.peer.ssh_alias = existing.ssh_alias
                    return self.save_target(
                        target.model_copy(
                            update={
                                "id": existing.id,
                                "label": existing.label,
                            }
                        )
                    )
                if existing.peer:
                    if target.transport == "local":
                        return self.save_target(
                            target.model_copy(
                                update={
                                    "id": existing.id,
                                    "label": existing.label,
                                    "ssh_host": existing.peer.ssh_alias,
                                }
                            )
                        )
                    peer = existing.peer.model_copy(update={"ssh_alias": target.alias})
                    return self.save_target(existing.model_copy(update={"peer": peer}))
                if target.port != existing.port:
                    raise Conflict("Detach the saved connection before changing its tool port.")
                if existing.transport != target.transport:
                    local, ssh = (
                        (target, existing) if target.transport == "local" else (existing, target)
                    )
                    return self.save_target(
                        local.model_copy(
                            update={
                                "id": existing.id,
                                "label": existing.label,
                                "ssh_host": ssh.alias,
                                "registration": "enabled",
                            }
                        )
                    )
            if same_account and (target.port == existing.port):
                if existing.session_id is None and target.session_id:
                    raise Conflict("Verify the existing connection before adding another route.")
                if existing.registration == "detached":
                    return self.save_target(
                        target.model_copy(
                            update={
                                "id": existing.id,
                                "ssh_host": existing.ssh_host,
                            }
                        )
                    )
                raise Conflict(f"The selected remote runtime is already saved as {existing.label}.")
        return self.save_target(target)

    @property
    def active_targets(self):
        return {
            key: value for key, value in self.targets.items() if value.registration == "enabled"
        }

    def save_target(self, target: Target):
        if target.session_id and any(
            other.id != target.id and other.session_id == target.session_id
            for other in self.targets.values()
        ):
            raise Conflict("Another saved connection already owns this session.")
        records = {**self.targets, target.id: target}
        self.save(
            self.connections_file,
            {str(key): value.model_dump(mode="json") for key, value in records.items()},
        )
        self.targets = records
        return target

    def remember_threads(self, items):
        observed = {str(uuid5(UUID(item["target"]), item["id"])): item for item in items}
        if any(self.threads.get(key) != value for key, value in observed.items()):
            threads = {**self.threads, **observed}
            self.save(self.threads_file, threads)
            self.threads = threads
        return observed

    def remember_listing(self, target: str, archived: bool, refs):
        """Keep the latest first page separate from long-lived thread references."""
        key = f"{target}:{'ended' if archived else 'open'}"
        page = list(refs)[:50]
        if self.listings.get(key) != page:
            listings = {**self.listings, key: page}
            self.save(self.listings_file, listings)
            self.listings = listings

    def offline_threads(self, target: str, archived: bool):
        key = f"{target}:{'ended' if archived else 'open'}"
        for ref in self.listings.get(key, ()):
            item = self.threads.get(ref)
            if item and item["target"] == target and item.get("archived") == archived:
                yield ref, item

    def settings(self, target: UUID, thread: str):
        return self.thread_settings.get(str(uuid5(target, thread)), {})

    def change_settings(self, target: UUID, thread: str, changes: dict):
        ref = str(uuid5(target, thread))
        current = self.settings(target, thread)
        result = {**current, **changes, "revision": current.get("revision", 0) + 1}
        index = {**self.thread_settings, ref: result}
        self.save(self.settings_file, index)
        self.thread_settings = index
        return result

    def reserve(self, target: UUID, key: UUID, operation: str, payload):
        key = str(key)
        fingerprint = hashlib.sha256(
            json.dumps([str(target), operation, payload], sort_keys=True).encode()
        ).hexdigest()
        if existing := self.commands.get(key):
            if existing["fingerprint"] != fingerprint:
                raise Conflict("This command ID is already bound to a different operation.")
            return existing, False
        command = {
            "fingerprint": fingerprint,
            "state": "pending",
            "created_at": datetime.now(UTC).isoformat(),
            "target_id": str(target),
            "operation": operation,
        }
        if operation == "send":
            command["thread_id"] = payload[0]
        self.write_command(key, command)
        return command, True

    def settle(self, key: UUID, state: str, **fields):
        key = str(key)
        command = {**self.commands[key], "state": state, **fields}
        self.write_command(key, command)
        return command

    def write_command(self, key, command):
        commands = {**self.commands, key: command}
        self.save(self.journal_file, commands)
        self.commands = commands
