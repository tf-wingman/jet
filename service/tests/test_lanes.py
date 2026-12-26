import json
import subprocess
import sys
from unittest.mock import Mock

import pytest

from jet.tools import host_reader
from jet.tools.lane import Lane, LaneError, command, proxy


def test_lane_check_reports_counts_without_owners_or_page_details(monkeypatch):
    data = {"sessions": {"private": {}}, "tabs": {"secret": {}}, "browser": None}
    result = Mock(stdout=json.dumps(data))
    run = Mock(side_effect=[result, OSError()])
    monkeypatch.setattr(host_reader.subprocess, "run", run)
    monkeypatch.setattr(host_reader.os, "access", lambda *args: True)
    report = host_reader.lanes(["chrome_01", "invalid", "chrome_02", "chrome_isolated"])
    assert report["claims"] == {
        "chrome_01": {"sessions": 1, "tabs": 1, "exclusive": False},
        "chrome_02": None,
    }
    assert [call.args[0] for call in run.call_args_list] == [
        [host_reader.LANE_HELPER, "status", "01"],
        [host_reader.LANE_HELPER, "status", "02"],
    ]


def pages(*ids):
    return {
        "result": {
            "structuredContent": {
                "pages": [
                    {"id": page, "url": f"https://example.org/{page}", "selected": page == ids[-1]}
                    for page in ids
                ]
            }
        }
    }


def test_lane_mappings():
    assert "--page-id-routing" in command("01")
    assert "--experimental-structured-content" in command("01")
    assert "--browser-url=http://127.0.0.1:9222" in command("01")
    assert "--browser-url=http://127.0.0.1:9230" in command("09")
    assert "--browser-url=http://127.0.0.1:9221" in command("vault")
    assert "--isolated" in command("isolated")
    assert not any("browser-url" in flag for flag in command("isolated"))


def test_lane_checks_page_and_target_ownership():
    lane = Lane("01")
    tabs = []
    operations = []

    def helper(action, *args):
        operations.append((action, *args))
        return list(tabs)

    lane.helper = helper

    def send(name, args):
        if name == "click":
            assert args["pageId"] == 7
        if name == "new_page":
            tabs.append(
                {
                    "target_id": "tab-A",
                    "url": "https://example.org/7",
                    "owner": {"session_id": lane.session, "pid": int(lane.owner)},
                }
            )
        return pages(1, 7) if tabs else pages(1)

    with pytest.raises(LaneError, match="new_page"):
        lane.call("click", {}, send)
    assert operations[:2] == [("join",), ("ensure",)]
    lane.call("new_page", {}, send)
    assert operations[-1] == ("claim-tab", "tab-A")
    assert lane.call("click", {}, send) == pages(1, 7)
    with pytest.raises(LaneError):
        lane.call("click", {"pageId": 1}, send)
    with pytest.raises(LaneError):
        lane.call("performance_start_trace", {}, send)
    with pytest.raises(LaneError):
        lane.call("evaluate_script", {"pageId": 7, "serviceWorkerId": 4}, send)
    tabs[0]["owner"] = None
    with pytest.raises(LaneError):
        lane.call("click", {"pageId": 7}, send)
    lane.release()
    assert operations[-1] == ("release",)


def test_fail_closed_on_ambiguous_tabs():
    lane = Lane("02")
    lane.helper = Mock(side_effect=[None, None, [], [{"target_id": "a"}, {"target_id": "b"}]])
    with pytest.raises(LaneError, match="identify"):
        lane.call("new_page", {}, Mock(side_effect=[pages(1), pages(1, 2)]))
    assert not lane.owned


def test_lane_gateway_lazy_start_and_routing():
    lane = Lane("01")
    lane.helper = Mock(return_value=[])
    requests = [
        {"id": 1, "method": "tools/list"},
        {"id": 2, "method": "tools/call", "params": {"name": "click"}},
        {"id": 3, "method": "tools/call", "params": {"name": "list_pages"}},
    ]
    results = []
    program = """
import json, sys
for line in sys.stdin:
    message = json.loads(line)
    if message["method"] == "tools/list":
        result = {"tools": [{"name":"performance_start_trace"}, {"name":"new_page"}]}
    else:
        assert message["params"]["name"] == "list_pages"
        result = {"structuredContent":{"pages":[]}}
    print(json.dumps({"id":message["id"],"result":result}), flush=True)
"""
    with subprocess.Popen(
        [sys.executable, "-c", program], text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    ) as process:
        proxy(lane, process, [json.dumps(requests[0])], results.append)
        lane.helper.assert_not_called()
        proxy(lane, process, map(json.dumps, requests[1:]), results.append)
    assert results[0]["result"]["tools"] == [{"name": "new_page"}]
    assert results[1]["result"]["isError"]
    assert [reply["id"] for reply in results] == [1, 2, 3]
