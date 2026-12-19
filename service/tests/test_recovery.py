from uuid import uuid4

import pytest

from jet.connectors import connector
from jet.connectors.opencode.adapter import (
    current_open_prompt,
    open_turn_result,
    opencode_decisions,
)
from jet.runtime import Runtime
from jet.state import State, Target


class PagedCodex:
    def __init__(self, pages):
        self.pages = pages
        self.cursors = []

    async def list_turns(self, _, cursor):
        self.cursors.append(cursor)
        return self.pages[cursor]


def completed(turn_id, key):
    return {
        "id": turn_id,
        "status": "completed",
        "items": [
            {"type": "userMessage", "clientId": str(key)},
            {"type": "agentMessage", "id": "reply"},
        ],
    }


@pytest.mark.asyncio
async def test_codex_does_not_conflate_duplicate_evidence_across_pages():
    key = uuid4()
    pages = {
        None: {"data": [completed("first", key)], "nextCursor": "older"},
        "older": {"data": [completed("second", key)], "nextCursor": None},
    }
    remote = PagedCodex(pages)
    assert await connector("codex").find_turn(remote, "thread", key) is None
    assert remote.cursors == [None, "older"]
    pages["older"]["data"] = []
    state, receipt = await connector("codex").find_turn(remote, "thread", key)
    assert (state, receipt["turn_id"], receipt["output_entry_id"]) == (
        "completed",
        "first",
        "reply",
    )


def test_opencode_recovery_binds_the_completion_to_the_exact_prompt():
    messages = [
        {"id": "idle2", "type": "idle", "outcome": "succeeded"},
        {"id": "reply2", "type": "assistant"},
        {"id": "prompt2", "type": "user"},
        {"id": "idle1", "type": "idle", "outcome": "failed"},
        {"id": "prompt1", "type": "user"},
    ]
    assert open_turn_result(messages, "prompt1") == (
        "failed",
        {"message_id": "prompt1", "output_entry_id": None},
    )
    assert open_turn_result(messages, "missing") is None
    assert current_open_prompt(messages) is None
    assert current_open_prompt(messages[1:]) == "prompt2"


@pytest.mark.asyncio
async def test_open_code_form_reply_is_typed_and_bound_to_the_owned_turn(tmp_path):
    class FormRuntime:
        def __init__(self):
            self.answers = []

        async def list_messages(self, thread):
            assert thread == "ses_form"
            return {"data": [{"type": "user", "id": "msg_current"}]}

        async def decisions(self, thread, kind):
            assert thread == "ses_form"
            if kind == "permission":
                return []
            return [
                {"id": "frm_other", "sessionID": "ses_other"},
                {
                    "id": "frm_current",
                    "sessionID": thread,
                    "title": "Configure fixture",
                    "fields": [{"key": "run", "type": "boolean", "required": True}],
                },
            ]

        async def answer(self, thread, kind, form, response):
            self.answers.append((thread, kind, form, response))

    local = Runtime(State(tmp_path / "config", tmp_path / "state"))
    target = local.state.add(
        Target(
            id=uuid4(),
            label="Host",
            alias="host",
            provider="opencode",
            account="dev",
            hostname="host",
            version="2",
        )
    )
    remote = FormRuntime()
    decisions = await opencode_decisions(remote, "ses_form", uuid4(), {})
    [request] = decisions
    local.turns[target.id, "ses_form"] = {
        "turn_id": "msg_current",
        "decisions": decisions,
        "remote": remote,
    }
    stale = await local.control(
        target, "ses_form", "msg_old", uuid4(), "answer", request_id=request, choice='{"run": true}'
    )
    assert stale["state"] == "target_finished"
    invalid = await local.control(
        target, "ses_form", "msg_current", uuid4(), "answer", request_id=request, choice="[]"
    )
    assert invalid["state"] == "rejected"
    accepted = await local.control(
        target,
        "ses_form",
        "msg_current",
        uuid4(),
        "answer",
        request_id=request,
        choice='{"run": true}',
    )
    assert accepted["state"] == "delivered"
    assert remote.answers == [("ses_form", "form", "frm_current", {"answer": {"run": True}})]
