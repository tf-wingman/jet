from uuid import uuid4

import pytest

from air_command.runtime import Runtime, current_open_prompt, open_turn_result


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
    assert await Runtime.find_codex_turn(remote, "thread", key) is None
    assert remote.cursors == [None, "older"]
    pages["older"]["data"] = []
    state, receipt = await Runtime.find_codex_turn(remote, "thread", key)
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
