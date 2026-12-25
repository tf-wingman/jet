"""The contract between Jet's session runtime and a coding tool."""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from .. import ssh

if TYPE_CHECKING:
    from ..state import SshSettings


class ConnectorError(RuntimeError):
    """An explicit provider error. Server errors may follow an accepted write."""

    status = 400


class Disconnected(RuntimeError):
    """The provider did not confirm the outcome of a request."""


@dataclass(frozen=True)
class ObservedTurn:
    """Activity owned by another client. Only expose a turn ID if it can be steered."""

    revision: str
    started_at_ms: int | None
    waiting_for_input: bool
    steerable_id: str | None = None


def queue_input(turn, key, text, attachments):
    turn["waiting"][key] = (text.strip() or attachments[0][1])[:160]


def input_delivered(turn, key):
    """A provider has moved a pending message into the transcript."""
    if key in turn.get("waiting", {}):
        del turn["waiting"][key]
        turn["input_revision"] = str(key)
        turn["reply"] = ""
    elif key == turn.get("key") and not turn.get("input_revision"):
        turn["input_revision"] = str(key)


class Connector[Remote](ABC):
    """Stateless adapter. Connections, turns and credentials belong to one target."""

    id: str
    name: str
    default_port: int | None = None
    password_required = False
    native_archive = False
    retry_create = False
    actions: tuple[str, ...] = ()
    steer: Callable[[Remote, str, dict, UUID, str, list], Awaitable[str | None]] | None = None
    observe: Callable[[Remote, str], Awaitable[ObservedTurn | None]] | None = None

    def describe(self):
        return {
            "id": self.id,
            "name": self.name,
            "default_port": self.default_port,
            "password_required": self.password_required,
            "native_archive": self.native_archive,
            "actions": self.actions,
        }

    @abstractmethod
    async def identity(self, settings: SshSettings) -> tuple[str, str]: ...

    @abstractmethod
    async def start(self, settings: SshSettings) -> None: ...

    @abstractmethod
    async def workspace(self, settings: SshSettings, path: str) -> str: ...

    @abstractmethod
    async def stage(self, files, target, inputs) -> list: ...

    @abstractmethod
    async def release(self, files, target, path) -> bool: ...

    @abstractmethod
    def connect(self, settings: SshSettings) -> AbstractAsyncContextManager[Remote]: ...

    @abstractmethod
    async def probe(self, remote: Remote) -> str: ...

    @abstractmethod
    async def directory(
        self, remote: Remote, cursor, archived: bool
    ) -> tuple[list, str | None]: ...

    @abstractmethod
    async def read(self, remote: Remote, thread: str) -> dict: ...

    async def read_with_context(self, remote: Remote, thread: str):
        return await self.read(remote, thread), None

    @abstractmethod
    async def history(
        self, remote: Remote, thread: str, cursor, attach_work
    ) -> tuple[list, str | None]: ...

    @abstractmethod
    async def manage(self, remote: Remote, thread: str, changes: dict) -> dict: ...

    @abstractmethod
    async def models(
        self, remote: Remote, settings: SshSettings, workspace: str | None
    ) -> list: ...

    @abstractmethod
    async def create(
        self, remote: Remote, workspace: str, title: str, key: UUID, model: str | None
    ) -> dict: ...

    @abstractmethod
    async def run(
        self,
        remote: Remote,
        thread: str,
        turn: dict,
        model: str | None,
        effort: str | None,
        stage: Callable[[], Awaitable[list[tuple[Path, str]]]],
        record: Callable,
    ) -> None:
        """Stage validated inputs. Report the tool ID with record("running", turn_id=id).

        Jet updates the active turn and the durable receipt together. Use "queued"
        before "running" for asynchronous submissions. Report the final state with
        an optional output_entry_id once the tool confirms completion.
        """

    @abstractmethod
    async def find_turn(
        self, remote: Remote, thread: str, key: UUID
    ) -> tuple[str, dict] | None: ...

    @abstractmethod
    async def answer(
        self, remote: Remote, thread: str, turn_id: str, decision: dict, choice: str | None
    ) -> bool:
        """Return False if this decision no longer belongs to the active turn."""

    async def control(
        self, remote: Remote, thread: str, turn_id: str, key: UUID, action: str, text: str | None
    ):
        raise ValueError("This tool does not support the selected control.")

    async def command(self, remote: Remote, thread: str, name: str, text: str, key: UUID):
        raise ValueError(f"{self.name} does not support /{name}.")


class SshConnector[Remote](Connector[Remote]):
    """Shared host operations for tools running locally or over SSH."""

    start_command: tuple[str, ...]

    async def identity(self, settings):
        result = (await ssh.command(settings.ssh_alias, "id -un && uname -n")).strip().splitlines()
        if len(result) != 2 or not all(result):
            raise ssh.SshError("The account and hostname could not be verified.")
        return result[0], result[1]

    async def start(self, settings):
        try:
            await ssh.tool_command(settings.ssh_alias, self.start_command)
        except ssh.SshError as error:
            raise ssh.SshError("The selected coding runtime did not confirm startup.") from error

    async def workspace(self, settings, path):
        return await ssh.workspace(settings.ssh_alias, path)

    async def stage(self, files, target, inputs):
        if target.transport == "local":
            return await files.local(inputs)
        return await files.remote(target, inputs)

    async def release(self, files, target, path):
        if target.transport == "local":
            return await files.remove_local(path)
        return await files.remove_remote(target, path)


def selected_choice(decision, choice):
    if choice not in {item["id"] for item in decision["prompt"]["choices"]}:
        raise ValueError("Choose an offered response.")
    return {"decision": choice}


def context_usage(used, limit):
    if type(used) is int and used >= 0:
        return {"used": used, "limit": limit if type(limit) is int and limit > 0 else None}


def summary(id, title, workspace, updated, activity=None):
    return {
        "id": id,
        "title": title or "New thread",
        "workspace": workspace,
        "updated": updated,
        "activity": activity,
        "archived": False,
    }
