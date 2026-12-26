"""Cooperative Chrome lane ownership, shared by the gateway and native agents."""

import json
import os
import signal
import subprocess
import sys
from contextlib import suppress
from uuid import uuid4

HELPER = "/usr/local/bin/chrome-lane"
# Unknown or browser-wide operations require separate, explicit maintenance.
PAGE_TOOLS = frozenset(
    [
        "select_page",
        "close_page",
        "navigate_page",
        "wait_for",
        "handle_dialog",
        "resize_page",
        "emulate",
        "take_snapshot",
        "take_screenshot",
        "evaluate_script",
        "click",
        "click_at",
        "drag",
        "hover",
        "fill",
        "fill_form",
        "press_key",
        "type_text",
        "upload_file",
        "list_console_messages",
        "get_console_message",
        "list_network_requests",
        "get_network_request",
        "get_css_styles",
    ]
)


class LaneError(RuntimeError):
    pass


def command(lane):
    argv = ["npx", "-y", "chrome-devtools-mcp@latest"]
    if lane == "isolated":
        argv.extend(["--isolated", "--executable-path=/usr/bin/chromium"])
    else:
        port = 9221 if lane == "vault" else 9221 + int(lane)
        argv.extend(
            [
                f"--browser-url=http://127.0.0.1:{port}",
                "--experimental-structured-content",
                "--page-id-routing",
            ]
        )
    return [*argv, "--no-usage-statistics", "--no-performance-crux"]


def pages(reply):
    return reply.get("result", {}).get("structuredContent", {}).get("pages", [])


class Lane:
    def __init__(self, lane):
        self.lane = lane
        self.session = f"jet-{uuid4()}"
        self.owner = str(os.getpid())
        self.joined = False
        self.owned = {}

    def helper(self, action, *args):
        argv = [HELPER, action, self.lane, *args]
        if action != "tabs":
            argv.extend(["--session-id", self.session, "--owner-pid", self.owner])
        try:
            result = subprocess.run(
                argv, check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=25
            )
            if action == "tabs":
                return json.loads(result.stdout)["tabs"]
        except (OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
            raise LaneError(
                f"Could not {action} Chrome lane {self.lane}. Check chrome-lane."
            ) from error

    def release(self):
        if self.joined:
            self.helper("release")
            self.joined = False
            self.owned.clear()

    def call(self, name, args, send):
        if name not in PAGE_TOOLS | {"new_page", "list_pages"} or "serviceWorkerId" in args:
            raise LaneError("This operation is unavailable on shared Chrome lanes.")
        if not self.joined:
            self.helper("join")
            self.joined = True
            try:
                self.helper("ensure")
            except LaneError:
                self.release()
                raise
        current = send("list_pages", {})
        if name == "list_pages":
            return current
        tabs = self.helper("tabs")
        if name == "new_page":
            before = {tab["target_id"] for tab in tabs}
            old_ids = {page["id"] for page in pages(current)}
            reply = send(name, {**args, "background": False})
            if "error" in reply or reply.get("result", {}).get("isError"):
                return reply
            created = [p for p in pages(reply) if p["selected"] and p["id"] not in old_ids]
            fresh = [t for t in self.helper("tabs") if t["target_id"] not in before]
            if len(created) != 1 or len(fresh) != 1 or created[0]["url"] != fresh[0]["url"]:
                raise LaneError("Cannot identify the new tab safely. Open a new page and retry.")
            target = fresh[0]["target_id"]
            self.helper("claim-tab", target)
            self.owned[created[0]["id"]] = target
            return reply
        selected = next((p["id"] for p in pages(current) if p["selected"]), None)
        page = args.get("pageId", selected)
        if type(page) is not int:
            raise LaneError("Select an owned page before interacting.")
        target = self.owned.get(page)
        owned = [
            t
            for t in tabs
            if t["target_id"] == target
            and (t.get("owner") or {}).get("session_id") == self.session
            and str((t.get("owner") or {}).get("pid")) == self.owner
        ]
        if not owned or not any(
            p["id"] == page and p["url"] == owned[0]["url"] for p in pages(current)
        ):
            raise LaneError("Use new_page to open and claim a task tab before interacting.")
        reply = send(name, {**args, "pageId": page})
        if name == "close_page" and "error" not in reply and not reply["result"].get("isError"):
            del self.owned[page]
            self.helper("release-tab", target)
        return reply


def proxy(lane, child, requests, emit):
    """Serialize page selection and related calls through one MCP process."""

    def exchange(message):
        print(json.dumps(message), file=child.stdin, flush=True)
        if "id" not in message or "method" not in message:
            return None
        for line in child.stdout:
            reply = json.loads(line)
            if reply.get("id") == message["id"] and "method" not in reply:
                return reply
            if "id" not in reply:
                emit(reply)
        raise OSError("Chrome MCP disconnected.")

    def call(name, args):
        return exchange(
            {
                "jsonrpc": "2.0",
                "id": str(uuid4()),
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            }
        )

    for line in requests:
        message = json.loads(line)
        method = message.get("method")
        if method == "tools/call":
            params = message["params"]
            try:
                reply = lane.call(params["name"], params.get("arguments", {}), call)
            except LaneError as error:
                reply = {
                    "jsonrpc": "2.0",
                    "result": {"isError": True, "content": [{"type": "text", "text": str(error)}]},
                }
            reply["id"] = message["id"]
        else:
            reply = exchange(message)
            if method == "tools/list" and reply and "result" in reply:
                tools = reply["result"]["tools"]
                reply["result"]["tools"] = [
                    tool
                    for tool in tools
                    if tool["name"] in PAGE_TOOLS | {"new_page", "list_pages"}
                ]
        if reply:
            emit(reply)


def run(name):
    argv = command(name)
    if name == "isolated":
        os.execvp(argv[0], argv)
    lane = Lane(name)

    def shutdown(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    child = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        start_new_session=True,
    )
    try:
        proxy(lane, child, sys.stdin, lambda reply: print(json.dumps(reply), flush=True))
    finally:
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        with suppress(LaneError):
            lane.release()
