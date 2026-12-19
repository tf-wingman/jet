"""The installed coding tools, in the order presented by Jet."""

from .base import Connector
from .codex.adapter import CodexConnector
from .opencode.adapter import OpenCodeConnector

CONNECTORS: dict[str, Connector] = {
    adapter.id: adapter for adapter in (CodexConnector(), OpenCodeConnector())
}


def descriptions():
    return [adapter.describe() for adapter in CONNECTORS.values()]


def connector(provider: str) -> Connector:
    try:
        return CONNECTORS[provider]
    except KeyError:
        raise ValueError("Choose an installed coding tool.") from None
