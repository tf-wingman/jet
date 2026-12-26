from unittest.mock import Mock

import pytest

from jet.tools.lane import Lane, LaneError, command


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
