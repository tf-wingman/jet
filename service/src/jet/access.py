"""Private enrollment records. Only the host stores the relay registration secret."""

import base64
import secrets
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.fernet import Fernet
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import relay, ssh


def server_url(value: str):
    url = urlsplit(value.strip())
    if (
        not url.hostname
        or url.username is not None
        or url.query
        or url.fragment
        or url.path not in ("", "/")
        or url.port == 0
        or "\\" in value
        or any(c.isspace() for c in value.strip())
        or (
            url.scheme != "https"
            and not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1"))
        )
    ):
        raise ValueError("Use an HTTPS Jet Server address, or HTTP on loopback.")
    return f"{url.scheme}://{url.netloc}"


Servers = Annotated[
    list[Annotated[str, Field(max_length=384), AfterValidator(server_url)]], Field(max_length=8)
]


class Routes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    servers: Servers = Field(default_factory=list)
    ssh_alias: Annotated[str, AfterValidator(ssh.validate_alias)] | None = None


class Peer(Routes):
    channel: str = Field(pattern="^[0-9a-f]{64}$")
    port: int = Field(ge=1, le=65535)
    device: UUID
    key: str = Field(repr=False, pattern="^[A-Za-z0-9_-]{43}=$")

    def invite(self):
        return "jet1." + base64.urlsafe_b64encode(self.model_dump_json().encode()).decode()

    @classmethod
    def parse(cls, code: str):
        if code.startswith("jet1.") and len(code) <= 8192:
            try:
                return cls.model_validate_json(base64.urlsafe_b64decode(code[5:]))
            except ValueError, UnicodeError:
                pass
        raise ValueError("Paste a valid Jet pairing code.")


class Device(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    key: str = Field(default_factory=lambda: Fernet.generate_key().decode(), repr=False)


class Share(BaseModel):
    secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    servers: Servers = Field(default_factory=list)
    devices: dict[UUID, Device] = Field(default_factory=dict)

    @property
    def channel(self):
        return relay.address(self.secret)
