from uuid import uuid4

import pytest
from pydantic import ValidationError

from jet.state import Conflict, State, Target
from jet.tools.library import Assignment, Library, Server, Store

MCP = {"kind": "mcp", "name": "docs", "url": "https://example.org/mcp"}


def target(**changes):
    return Target.model_validate(
        {
            "transport": "local",
            "label": "Local",
            "provider": "codex",
            "id": uuid4(),
            "session_id": uuid4(),
            "hostname": "computer",
            "account": "user",
            "version": "1",
            **changes,
        }
    )


def test_tools_are_private_versioned_and_opt_in(tmp_path):
    state = State(tmp_path / "jet", tmp_path / "state")
    local = state.add(target())
    store = Store(state)
    draft = store.load()
    assert draft.items == [] and not store.path.exists()
    draft.items = [
        Assignment(tool=MCP, sessions=[local.session_id]),
        Assignment(tool={"kind": "lane", "name": "chrome_vault"}),
        Assignment(
            tool={"kind": "skill", "name": "test", "description": "Test", "body": "Run"},
            enabled=False,
            sessions=[local.session_id],
        ),
    ]
    assert store.save(draft).revision == 1
    assert store.path.stat().st_mode & 0o777 == 0o600
    assert store.load().for_session(local.session_id) == [Server(**MCP)]
    assert not store.load().for_session(uuid4())
    with pytest.raises(Conflict):
        store.save(draft)
    with pytest.raises(ValueError, match="directly connected"):
        store.save(Library(revision=1, items=[Assignment(tool=MCP, sessions=[uuid4()])]))
    assert store.load().revision == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "../x"},
        {"argv": ["echo"]},
        {"url": "http://example.org"},
        {"url": "https://user:key@example.org"},
        {"url": "https://example.org/?key=v"},
        {"url": "", "argv": [""]},
        {"env": {"KEY": "test"}},
        {"password": "no"},
    ],
)
def test_invalid_mcp(changes):
    with pytest.raises(ValidationError):
        Server.model_validate({**MCP, **changes})


def test_lane_and_name_validation():
    with pytest.raises(ValidationError):
        Assignment(tool={"kind": "lane", "name": "chrome_10"})
    with pytest.raises(ValidationError):
        Library(items=[Assignment(tool=MCP)] * 2)


def test_plugin_contributions_use_one_switch_and_cannot_shadow_tools():
    session = uuid4()
    manifest = {
        "kind": "plugin",
        "version": 1,
        "name": "research",
        "description": "Research",
        "contributes": [MCP, {"kind": "lane", "name": "chrome_01"}],
    }
    bundle = Assignment(tool=manifest, sessions=[session])
    library = Library(items=[bundle])
    assert [tool.name for tool in library.for_session(session)] == ["docs", "chrome_01"]
    bundle.enabled = False
    assert library.for_session(session) == []
    with pytest.raises(ValidationError, match="unique"):
        Library(items=[bundle, Assignment(tool=MCP)])
    for invalid in [{"version": 2}, {"contributes": [manifest]}, {"on_install": "run"}]:
        with pytest.raises(ValidationError):
            Assignment(tool={**manifest, **invalid})


def test_native_plugins_are_provider_scoped(tmp_path):
    state = State(tmp_path, tmp_path)
    local = state.add(target())
    tool = {
        "name": "review",
        "kind": "provider",
        "provider": "opencode",
        "identifier": "@example/test@1.2.3",
        "active": True,
    }
    with pytest.raises(ValueError, match="provider"):
        Store(state).save(Library(items=[Assignment(tool=tool, sessions=[local.session_id])]))
    with pytest.raises(ValidationError):
        Assignment(tool={**tool, "identifier": "file:///untrusted"})
    codex = {**tool, "provider": "codex", "identifier": "review@local", "active": False}
    override = Assignment(tool=codex, sessions=[local.session_id])
    saved = Store(state).save(Library(items=[override]))
    assert saved.for_session(local.session_id)[0].active is False
    with pytest.raises(ValidationError, match="one override"):
        Library(items=[override, Assignment(tool={**codex, "name": "other"})])


def test_disabled_accounts_keep_their_previous_assignments_only(tmp_path):
    state = State(tmp_path, tmp_path)
    session = state.add(target())
    store = Store(state)
    saved = store.save(Library(items=[Assignment(tool=MCP, sessions=[session.session_id])]))
    state.save_target(session.model_copy(update={"registration": "disabled"}))
    saved.items.append(Assignment(tool={**MCP, "name": "other"}))
    saved = store.save(saved)
    assert saved.items[0].sessions == [session.session_id]
    saved.items[1].sessions = [session.session_id]
    with pytest.raises(ValueError, match="directly connected"):
        store.save(saved)
    saved.items[1].sessions.clear()
    saved.items[0].sessions.clear()
    assert not store.save(saved).for_session(session.session_id)
    with pytest.raises(ValidationError, match="only once"):
        Library(items=[Assignment(tool=MCP, sessions=[session.session_id] * 2)])
