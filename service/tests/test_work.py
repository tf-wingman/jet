from uuid import uuid4

from jet.connectors.codex.adapter import codex_work
from jet.connectors.opencode.adapter import opencode_work
from jet.work import report


def test_provider_work_preserves_failure_and_diff_and_scopes_its_id():
    target = uuid4()
    items = list(
        codex_work(
            [
                {
                    "id": "command",
                    "type": "commandExecution",
                    "status": "completed",
                    "command": "test command",
                    "exitCode": 7,
                    "aggregatedOutput": "diagnostics",
                },
                {
                    "id": "file",
                    "type": "fileChange",
                    "status": "completed",
                    "changes": [
                        {
                            "kind": {"type": "update"},
                            "path": "readme.md",
                            "diff": "-before\n+after",
                        }
                    ],
                },
            ]
        )
    )
    summary, details = report(target, "thread", "entry", iter(items))
    assert summary["paths"] == ["readme.md"]
    assert (summary["commands"], summary["failed"]) == (1, 1)
    assert details["items"][0]["output"] == "diagnostics"
    assert details["items"][1]["files"][0]["diff"] == "-before\n+after"
    assert summary["request_id"] == details["request_id"]
    assert summary["request_id"] != report(target, "other", "entry", iter(items))[0]["request_id"]


def test_open_code_native_tool_parts_keep_errors_and_output():
    items = list(
        opencode_work(
            [
                {
                    "id": "shell",
                    "type": "tool",
                    "name": "shell",
                    "state": {
                        "status": "completed",
                        "input": {"command": "printf fixture"},
                        "metadata": {"exit": 0},
                        "content": [{"type": "text", "text": "fixture"}],
                    },
                },
                {
                    "id": "edit",
                    "type": "tool",
                    "name": "edit",
                    "state": {"status": "error", "input": {"path": "/work/fixture"}},
                },
            ]
        )
    )
    assert (items[0]["output"], items[0]["exit_code"]) == ("fixture", 0)
    assert (items[1]["state"], items[1]["files"][0]["path"]) == ("failed", "/work/fixture")
