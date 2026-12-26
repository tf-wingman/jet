"""MCP entry point installed in a private Jet profile. Python 3.9+ standard library only."""

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from threading import BoundedSemaphore, Lock, Thread
from urllib.parse import urlsplit

LIMIT = 16 * 1024 * 1024


def messages(response):
    if response.status == 202:
        return
    if response.status != 200:
        raise ValueError("MCP request failed.")
    if response.headers.get_content_type() == "application/json":
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("Response too large.")
        yield json.loads(data)
        return
    if response.headers.get_content_type() != "text/event-stream":
        raise ValueError("Invalid MCP transport.")
    data = bytearray()
    while True:
        line = response.readline(LIMIT + 1)
        if not line:
            break
        if len(line) + len(data) > LIMIT:
            raise ValueError("Event too large.")
        if line.startswith(b"data:"):
            data.extend(line[5:])
        elif not line.strip() and data:
            if data.strip():
                yield json.loads(data)
            data.clear()


def streamable_http(url, token):
    """Bridge request streams to stdio without forwarding credentials on redirects."""
    endpoint = urlsplit(url)
    transport = HTTPSConnection if endpoint.scheme == "https" else HTTPConnection
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    output = Lock()
    capacity = BoundedSemaphore(16)

    def emit(message):
        with output:
            print(json.dumps(message), flush=True)

    def send(message):
        connection = transport(endpoint.hostname, endpoint.port, timeout=120)
        try:
            connection.request("POST", endpoint.path or "/", json.dumps(message), headers)
            response = connection.getresponse()
            initialize = message.get("method") == "initialize"
            if initialize and response.getheader("Mcp-Session-Id"):
                headers["Mcp-Session-Id"] = response.getheader("Mcp-Session-Id")
            for reply in messages(response):
                complete = "method" not in reply and reply.get("id") == message.get("id")
                if initialize and complete and "result" in reply:
                    headers["MCP-Protocol-Version"] = reply["result"]["protocolVersion"]
                emit(reply)
                if complete:
                    return
            if "method" in message and "id" in message:
                raise ValueError("MCP stream ended early.")
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            if "method" in message and "id" in message:
                emit(
                    {
                        "jsonrpc": "2.0",
                        "id": message["id"],
                        "error": {"code": -32000, "message": "Jet MCP request failed."},
                    }
                )
        finally:
            connection.close()
            capacity.release()

    with ThreadPoolExecutor(max_workers=8) as workers:
        for line in sys.stdin:
            message = json.loads(line)
            capacity.acquire()
            if message.get("method") in ("initialize", "notifications/initialized"):
                send(message)
            else:
                workers.submit(send, message)
    if "Mcp-Session-Id" in headers:
        connection = transport(endpoint.hostname, endpoint.port, timeout=3)
        try:
            connection.request("DELETE", endpoint.path or "/", headers=headers)
            connection.getresponse()
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()


def credential(root, name):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name):
        raise ValueError("Invalid credential name.")
    path = root / "credentials" / name
    info = path.lstat()
    if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("Insecure credential file.")
    return path.read_text(encoding="utf-8")


def skills(root, requests, emit):
    """Expose the assigned catalog without changing a daemon's global skill roots."""
    versions = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
    for line in requests:
        request = json.loads(line)
        if "id" not in request or "method" not in request:
            continue
        method = request["method"]
        params = request.get("params", {})
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
        catalog = {s["name"]: s for s in profile["tools"] if s["kind"] == "skill"}
        if method == "initialize":
            version = params.get("protocolVersion")
            reply["result"] = {
                "protocolVersion": version if version in versions else "2025-11-25",
                "serverInfo": {"name": "jet-skills", "version": "1"},
                "capabilities": {"tools": {}},
                "instructions": "Use read_skill for assigned Jet skills, including explicit $name requests.",
            }
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            summary = "\n".join(
                "$" + s["name"] + " — " + s["description"] for s in catalog.values()
            )
            tool = {
                "name": "read_skill",
                "description": "Load Jet skill instructions.\n" + summary[:8000],
                "annotations": {"readOnlyHint": True, "openWorldHint": False},
                "inputSchema": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {"name": {"type": "string", "enum": sorted(catalog)}},
                },
            }
            reply["result"] = {"tools": [tool] if catalog else []}
        elif method == "tools/call" and params.get("name") == "read_skill":
            name = params.get("arguments", {}).get("name")
            item = catalog.get(name) if isinstance(name, str) else None
            text = item["body"] if item else "This Jet skill is unavailable."
            reply["result"] = {"isError": not item, "content": [{"type": "text", "text": text}]}
        else:
            reply["error"] = {"code": -32601, "message": "Unknown Jet skills method."}
        emit(reply)


def scoped(root, name, session):
    """OpenCode registers by directory. Limit the advertised surface and bind calls to one session."""
    child = subprocess.Popen(
        [sys.executable, "-I", "-S", str(root / "gateway.py"), name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    output = Lock()
    initialize = None

    def emit(message):
        with output:
            print(json.dumps(message), flush=True)

    def responses():
        for line in child.stdout:
            message = json.loads(line)
            if initialize is not None and message.get("id") == initialize and "result" in message:
                caps = message["result"].get("capabilities", {})
                message["result"]["capabilities"] = {"tools": caps.get("tools", {})}
            emit(message)

    reader = Thread(target=responses, daemon=True)
    reader.start()
    try:
        for line in sys.stdin:
            request = json.loads(line)
            method = request.get("method")
            if method == "initialize":
                initialize = request.get("id")
            elif method == "tools/call":
                params = request.get("params", {})
                caller = params.get("_meta", {}).pop("ai.opencode/sessionID", None)
                if caller != session:
                    emit(
                        {
                            "jsonrpc": "2.0",
                            "id": request.get("id"),
                            "error": {
                                "code": -32000,
                                "message": "Tool belongs to another Jet thread.",
                            },
                        }
                    )
                    continue
            elif method and method not in (
                "ping",
                "notifications/initialized",
                "notifications/cancelled",
                "tools/list",
            ):
                if "id" in request:
                    emit(
                        {
                            "jsonrpc": "2.0",
                            "id": request["id"],
                            "error": {"code": -32601, "message": "Only tools are available."},
                        }
                    )
                continue
            print(json.dumps(request), file=child.stdin, flush=True)
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        reader.join(timeout=1)


def start(root, name):
    if name == "--skills":
        return skills(root, sys.stdin, lambda msg: print(json.dumps(msg), flush=True))
    # Resolve at start so a removed assignment cannot be restarted from stale provider config.
    profile = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    tool = next(item for item in profile["tools"] if item["name"] == name)
    if tool["kind"] == "lane":
        sys.path.insert(0, str(root))
        import lane

        return lane.run(name.removeprefix("chrome_"))
    if tool["kind"] != "mcp":
        raise ValueError("Unknown tool.")
    if tool["url"]:
        token = credential(root, tool["token"]) if tool["token"] else None
        return streamable_http(tool["url"], token)
    argv = tool["argv"]
    environment = dict(os.environ)
    for key, binding in tool["env"].items():
        environment[key] = credential(root, binding)
    os.execvpe(argv[0], argv, environment)


if __name__ == "__main__":
    try:
        directory = Path(__file__).resolve().parent
        if len(sys.argv) == 3:
            scoped(directory, sys.argv[1], sys.argv[2])
        else:
            start(directory, sys.argv[1])
    except (OSError, ValueError, KeyError, IndexError, StopIteration):
        sys.exit("Jet could not start the MCP server. Check its configuration and credentials.")
