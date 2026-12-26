"""Private, versioned tool definitions with explicit native session assignments."""

import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..state import Conflict, State

Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
Argument = Annotated[str, Field(min_length=1, max_length=4096, pattern=r"^[^\x00]+$")]


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name


class Server(Definition):
    kind: Literal["mcp"]
    argv: list[Argument] = Field(default_factory=list, max_length=64)
    url: str = Field(default="", max_length=2048)
    env: dict[Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")], Name] = Field(
        default_factory=dict, max_length=32
    )
    token: Name | None = None
    approval: Literal["ask", "allow"] = "ask"

    @model_validator(mode="after")
    def validate_transport(self):
        if bool(self.argv) == bool(self.url):
            raise ValueError("Choose a command or an HTTP endpoint.")
        if self.argv and (not self.argv[0].strip() or self.token):
            raise ValueError("Commands require an executable and use environment bindings.")
        if self.url:
            parsed = urlsplit(self.url)
            if (
                not parsed.hostname
                or parsed.username is not None
                or parsed.query
                or parsed.fragment
                or any(c.isspace() or c == "\\" for c in self.url)
                or parsed.scheme not in {"https", "http"}
                or (
                    parsed.scheme == "http"
                    and parsed.hostname not in {"127.0.0.1", "::1", "localhost"}
                )
                or self.env
            ):
                raise ValueError("Use HTTPS or loopback HTTP without embedded credentials.")
            _ = parsed.port
        return self


class Skill(Definition):
    kind: Literal["skill"]
    description: str = Field(min_length=1, max_length=512)
    body: str = Field(min_length=1, max_length=65536)


class Lane(Definition):
    kind: Literal["lane"]
    name: Annotated[str, Field(pattern=r"^chrome_(0[1-9]|vault|isolated)$")]


Tool = Annotated[Server | Skill | Lane, Field(discriminator="kind")]


class Plugin(Definition):
    """A portable Jet manifest. Contributions inherit their plugin's scope and switch."""

    kind: Literal["plugin"]
    version: Literal[1]
    description: str = Field(min_length=1, max_length=512)
    contributes: list[Tool] = Field(min_length=1, max_length=32)


class ProviderPlugin(Definition):
    """A native plugin activation override, separate from a Jet manifest."""

    kind: Literal["provider"]
    provider: Literal["codex", "opencode"]
    identifier: str = Field(min_length=1, max_length=160)
    active: bool

    @model_validator(mode="after")
    def valid_identifier(self):
        if self.provider == "codex":
            if not re.fullmatch(r"[\w-]+@[\w-]+", self.identifier, re.ASCII):
                raise ValueError("Enter an installed Codex plugin ID such as name@marketplace.")
        elif not re.fullmatch(r"(?:@[\w.-]+/)?[\w][\w.-]*(?:@[\w.-]+)?", self.identifier, re.ASCII):
            raise ValueError("Enter an OpenCode plugin ID or package name.")
        return self


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Tool | Plugin | ProviderPlugin = Field(discriminator="kind")
    enabled: bool = True
    sessions: list[UUID] = Field(default_factory=list, max_length=128)

    def definitions(self) -> list[Tool | ProviderPlugin]:
        return self.tool.contributes if isinstance(self.tool, Plugin) else [self.tool]


class Library(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    revision: int = Field(default=0, ge=0)
    items: list[Assignment] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def unique_names(self):
        names = [item.tool.name for item in self.items]
        for item in self.items:
            if len(set(item.sessions)) != len(item.sessions):
                raise ValueError("Select each session only once.")
            if isinstance(item.tool, Plugin):
                names.extend(tool.name for tool in item.definitions())
        if len(names) != len(set(names)):
            raise ValueError("Tool names must be unique.")
        if len(names) > 256:
            raise ValueError("The library supports up to 256 definitions.")
        overrides = [
            (item.tool.provider, item.tool.identifier)
            for item in self.items
            if isinstance(item.tool, ProviderPlugin)
        ]
        if len(overrides) != len(set(overrides)):
            raise ValueError("Only one override is allowed for each native plugin.")
        return self

    def for_session(self, session: UUID) -> list[Tool | ProviderPlugin]:
        return [
            tool
            for item in self.items
            if item.enabled and session in item.sessions
            for tool in item.definitions()
        ]


class Store:
    def __init__(self, state: State):
        self.path = state.connections_file.with_name("tools.json")
        self.profiles = state.journal_file.with_name("tool-profiles.json")
        self.state = state

    def installed(self) -> dict[str, str]:
        """Track Jet-managed profiles so removing the last assignment still syncs."""
        return State.read(self.profiles)

    def remember(self, session: UUID, digest: str | None):
        installed = self.installed()
        key = str(session)
        if installed.get(key) == digest:
            return
        if digest:
            installed[key] = digest
        else:
            installed.pop(key, None)
        State.save(self.profiles, installed)

    def load(self) -> Library:
        return Library.model_validate(State.read(self.path))

    def save(self, draft: Library) -> Library:
        current = self.load()
        if draft.revision != current.revision:
            raise Conflict("Tools changed elsewhere. Reload before saving.")
        available = {
            target.session_id: target.provider
            for target in self.state.active_targets.values()
            if target.direct and target.provider in {"codex", "opencode"}
        }
        previous = {item.tool.name: item for item in current.items}
        for item in draft.items:
            original = previous.get(item.tool.name)
            for key in item.sessions:
                if key not in available:
                    # Keep a disabled account's assignment when editing other entries.
                    if original and original.tool == item.tool and key in original.sessions:
                        continue
                    raise ValueError("Assign tools to active, directly connected sessions only.")
                if isinstance(item.tool, ProviderPlugin) and available[key] != item.tool.provider:
                    raise ValueError("Select a session for the plugin's provider.")
        saved = draft.model_copy(update={"revision": current.revision + 1})
        State.save(self.path, saved.model_dump(mode="json"))
        return saved
