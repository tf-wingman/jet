from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from air_command.server import application
from air_command.state import Conflict, State, Target


def test_command_key_survives_restart_and_preserves_target(tmp_path):
    target, other, key = uuid4(), uuid4(), uuid4()
    state = State(tmp_path / "config", tmp_path / "state")
    assert state.reserve(target, key, "send", ["ses_1", "Hello"])[1]
    state.settle(key, "queued", message_id="msg_1")
    reopened = State(tmp_path / "config", tmp_path / "state")
    row, fresh = reopened.reserve(target, key, "send", ["ses_1", "Hello"])
    assert not fresh
    assert row["message_id"] == "msg_1"
    with pytest.raises(Conflict):
        reopened.reserve(other, key, "send", ["ses_1", "Hello"])
    with pytest.raises(Conflict):
        reopened.reserve(target, key, "send", ["ses_1", "Changed"])


def test_browser_guard_rejects_credentials_and_setup_requests_from_another_origin(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    app = application(state, None, 58426, tmp_path / "air-command.sock")
    with TestClient(app, base_url="http://127.0.0.1:58426") as browser:
        assert browser.get("/api/v1/targets").status_code == 401
        assert browser.get("/api/v1/targets", headers={"Host": "attacker.test"}).status_code == 403
        assert browser.post("/api/v1/login").status_code == 401
        assert browser.get("/login?key=bad").status_code == 403


def test_native_reader_keys_include_the_ssh_target(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    first, second = uuid4(), uuid4()
    refs = state.remember_threads(
        [
            {"id": "ses_same", "target": str(first), "title": "Same"},
            {"id": "ses_same", "target": str(second), "title": "Same"},
        ]
    )
    assert len(refs) == 2
    reopened = State(tmp_path / "config", tmp_path / "state")
    assert reopened.threads == refs
    reordered = reopened.remember_threads(list(reversed(list(refs.values()))))
    assert reordered == refs


def test_detached_ssh_connection_restores_the_same_identity(tmp_path):
    config = tmp_path / "config"
    data = tmp_path / "state"
    state = State(config, data)
    record = state.add(
        Target(
            id=uuid4(),
            label="Build host",
            alias="build",
            provider="codex",
            account="dev",
            hostname="build",
            version="1",
        )
    )
    key = uuid4()
    state.reserve(record.id, key, "send", ["thread", "Prompt"])
    state.save_target(record.model_copy(update={"registration": "detached"}))
    state = State(config, data)
    assert not state.active_targets
    assert state.commands[str(key)]["target_id"] == str(record.id)
    reconnected = state.add(record.model_copy(update={"id": uuid4(), "label": "Renamed"}))
    assert reconnected.id == record.id
    assert state.active_targets[record.id].label == "Renamed"


def test_previous_browser_origin_has_the_same_authentication(tmp_path):
    state = State(tmp_path / "config", tmp_path / "state")
    app = application(state, None, 58426, tmp_path / "air-command.sock", legacy_port=58425)
    with TestClient(app, base_url="http://127.0.0.1:58425") as browser:
        assert browser.get("/api/v1/targets").status_code == 401
        assert (
            browser.get("/api/v1/targets", headers={"Host": "127.0.0.1:58424"}).status_code == 403
        )
