"""Private, versioned tool definitions with explicit native session assignments."""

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


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Tool | Plugin = Field(discriminator="kind")
    enabled: bool = True
    sessions: list[UUID] = Field(default_factory=list, max_length=128)

    def definitions(self) -> list[Tool]:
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
            if isinstance(item.tool, Plugin):
                names.extend(tool.name for tool in item.definitions())
        if len(names) != len(set(names)):
            raise ValueError("Tool names must be unique.")
        if len(names) > 256:
            raise ValueError("The library supports up to 256 definitions.")
        return self

    def for_session(self, session: UUID) -> list[Tool]:
        return [
            tool
            for item in self.items
            if item.enabled and session in item.sessions
            for tool in item.definitions()
        ]


class Store:
    def __init__(self, state: State):
        self.path = state.connections_file.with_name("tools.json")
        self.state = state

    def load(self) -> Library:
        return Library.model_validate(State.read(self.path))

    def save(self, draft: Library) -> Library:
        current = self.load()
        if draft.revision != current.revision:
            raise Conflict("Tools changed elsewhere. Reload before saving.")
        available = {
            target.session_id or target.id
            for target in self.state.active_targets.values()
            if target.transport != "paired"
        }
        for item in draft.items:
            if not set(item.sessions) <= available:
                raise ValueError("Assign tools to active, directly connected sessions only.")
        saved = draft.model_copy(update={"revision": current.revision + 1})
        State.save(self.path, saved.model_dump(mode="json"))
        return saved
