import json
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from jet.tools import gateway
from jet.tools.library import Server


def invoke(root, tool, data=""):
    script = root / "gateway.py"
    shutil.copyfile(gateway.__file__, script)
    profile = {"tools": [Server(**tool).model_dump()] if tool else []}
    (root / "profile.json").write_text(json.dumps(profile))
    return subprocess.run(
        [sys.executable, "-I", "-S", str(script), "docs"],
        input=data,
        check=False,
        text=True,
        capture_output=True,
        timeout=5,
    )


def test_stdio_gateway_preserves_argv_and_binds_only_selected_secrets(tmp_path):
    secrets = tmp_path / "credentials"
    secrets.mkdir()
    value = secrets / "token"
    value.write_text("private")
    value.chmod(0o600)
    program = """
import os, sys
assert os.environ["TEST_KEY"] == "private"
assert sys.argv[1:] == ["$TEST_KEY", "two words"]
print(sys.stdin.readline().strip())
"""
    tool = {
        "name": "docs",
        "kind": "mcp",
        "env": {"TEST_KEY": "token"},
        "argv": [sys.executable, "-c", program, "$TEST_KEY", "two words"],
    }
    result = invoke(tmp_path, tool, '{"id":1}\n')
    assert result.returncode == 0 and result.stdout == '{"id":1}\n'
    assert "private" not in result.stderr
    value.chmod(0o644)
    assert invoke(tmp_path, tool).returncode != 0
    value.unlink()
    assert invoke(tmp_path, tool).returncode != 0
    assert invoke(tmp_path, None).returncode != 0


def test_streamable_http_authentication_session_and_events(tmp_path):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append((self.command, self.headers))
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if message["method"] == "initialize":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Mcp-Session-Id", "session")
                self.end_headers()
                self.wfile.write(b'{"id":1,"result":{"protocolVersion":"2025-11-25"}}')
            elif "id" not in message:
                self.send_response(202)
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b': ping\n\ndata: {"id":2,"result":{"tools":[]}}\n\n')

        def do_DELETE(self):
            calls.append((self.command, self.headers))
            self.send_response(204)
            self.end_headers()

    key = tmp_path / "credentials/key"
    key.parent.mkdir()
    key.write_text("private")
    key.chmod(0o600)
    with HTTPServer(("127.0.0.1", 0), Handler) as api:
        thread = Thread(target=api.serve_forever, daemon=True)
        thread.start()
        try:
            result = invoke(
                tmp_path,
                {
                    "kind": "mcp",
                    "name": "docs",
                    "token": "key",
                    "url": f"http://127.0.0.1:{api.server_port}/mcp",
                },
                '{"id":1,"method":"initialize"}\n{"method":"notifications/initialized"}\n'
                '{"id":2,"method":"tools/list"}\n',
            )
        finally:
            api.shutdown()
            thread.join()
    assert result.returncode == 0
    assert "private" not in result.stdout + result.stderr
    assert [json.loads(line)["id"] for line in result.stdout.splitlines()] == [1, 2]
    assert [call for call, _ in calls] == ["POST", "POST", "POST", "DELETE"]
    assert all(headers["authorization"] == "Bearer private" for _, headers in calls)
    assert all(headers["mcp-session-id"] == "session" for _, headers in calls[1:])
    assert calls[2][1]["mcp-protocol-version"] == "2025-11-25"


def test_skill_catalog_is_scoped_and_rechecks_removals(tmp_path):
    path = tmp_path / "profile.json"
    tool = {"kind": "skill", "name": "review", "description": "Review", "body": "Read the diff."}
    path.write_text(json.dumps({"tools": [tool]}))
    results = []

    def requests():
        yield '{"id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}'
        yield '{"method":"notifications/initialized"}'
        yield '{"id":2,"method":"tools/list"}'
        call = {
            "method": "tools/call",
            "params": {"name": "read_skill", "arguments": {"name": "review"}},
        }
        yield json.dumps({"id": 3, **call})
        path.write_text('{"tools":[]}')
        yield json.dumps({"id": 4, **call})

    gateway.skills(tmp_path, requests(), results.append)
    assert results[0]["result"]["protocolVersion"] == "2025-06-18"
    assert "$review" in results[1]["result"]["tools"][0]["description"]
    assert results[2]["result"]["content"][0]["text"] == "Read the diff."
    assert results[3]["result"]["isError"]


def test_opencode_gateway_filters_other_sessions_and_unscoped_methods(tmp_path):
    script = tmp_path / "gateway.py"
    shutil.copyfile(gateway.__file__, script)
    tool = {"kind": "skill", "name": "review", "description": "Review", "body": "private"}
    (tmp_path / "profile.json").write_text(json.dumps({"tools": [tool]}))
    requests = [
        {"id": 1, "method": "resources/read"},
        *[
            {
                "id": i,
                "method": "tools/call",
                "params": {
                    "name": "read_skill",
                    "arguments": {"name": "review"},
                    "_meta": {"ai.opencode/sessionID": session} if session else {},
                },
            }
            for i, session in enumerate(["ses_other", None, "ses_own"], start=2)
        ],
    ]
    result = subprocess.run(
        [sys.executable, "-I", "-S", str(script), "--skills", "ses_own"],
        input="\n".join(map(json.dumps, requests)),
        check=True,
        text=True,
        capture_output=True,
        timeout=5,
    )
    replies = sorted(map(json.loads, result.stdout.splitlines()), key=lambda item: item["id"])
    assert [reply["error"]["code"] for reply in replies[:3]] == [-32601, -32000, -32000]
    assert replies[3]["result"]["content"][0]["text"] == "private"
