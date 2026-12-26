"""Jet's per-user connection service and same-origin web server."""

import argparse
import asyncio
import base64
import errno
import getpass
import os
import secrets
import socket
import sys
import time
from contextlib import ExitStack, asynccontextmanager, contextmanager, suppress
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.staticfiles import StaticFiles

from . import native as native_routes
from . import ssh, terminal
from .attachments import Attachment
from .connectors import descriptions
from .connectors.base import ConnectorError, Disconnected
from .runtime import Runtime
from .sharing import Sharing
from .state import Conflict, ConnectionUpdate, SshSettings, State, data_directory
from .tools import routes as tool_routes

DEFAULT_PORT = 58426


class JetServer(uvicorn.Server):
    async def shutdown(self, sockets=None):
        # Uvicorn waits for HTTP responses before running the lifespan cleanup.
        # End long-lived desktop and CLI streams first so a restart can finish.
        self.config.app.state.stopping.set()
        await super().shutdown(sockets=sockets)


class CreateThread(BaseModel):
    key: UUID
    workspace: str = Field(min_length=1, max_length=4096)
    title: str = Field(min_length=1, max_length=200)
    model: str | None = None
    effort: str | None = None


class SendPrompt(BaseModel):
    key: UUID
    text: str = Field(max_length=131072)
    model: str | None = None
    effort: str | None = None
    attachments: list[Attachment] = Field(default_factory=list, max_length=32)


class ControlTurn(BaseModel):
    key: UUID
    turn_id: str
    action: Literal["steer", "interrupt", "answer"]
    text: str | None = Field(default=None, max_length=131072)
    request_id: str | None = None
    choice: str | None = Field(default=None, max_length=131072)


class ThreadSettings(BaseModel):
    revision: int = Field(ge=0)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    model: str | None = None
    effort: str | None = None
    archived: bool | None = None


def application(
    state: State,
    assets: Path | None,
    port: int,
    socket_path: Path,
):
    runtime = Runtime(state)
    origin = f"http://127.0.0.1:{port}"
    cookie = f"jet_session_{port}"
    hosts = {f"{name}:{port}" for name in ("127.0.0.1", "localhost")}
    native_server = str(socket_path)
    pending_login = {}
    sessions = {}

    @asynccontextmanager
    async def lifespan(_):
        await sharing.refresh()
        yield
        await sharing.close()
        tasks = list(runtime.jobs)
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.stopping = runtime.stopping

    def native(request):
        server = request.scope.get("server")
        return bool(server and server[0] == native_server and server[1] is None)

    @app.middleware("http")
    async def authorize(request, call_next):
        is_native = native(request)
        if not is_native and not request.url.path.startswith("/v1/sessions/"):
            if request.url.path.startswith("/native/"):
                return JSONResponse({"message": "This API requires the local socket."}, 403)
            host = request.headers.get("host")
            if host not in hosts:
                return JSONResponse({"message": "Use the local Jet address."}, 403)
            if request.url.path.startswith("/api/"):
                deadline = sessions.get(request.cookies.get(cookie), 0)
                if deadline <= time.monotonic():
                    return JSONResponse({"message": "Sign in to Jet first."}, 401)
                if (
                    request.method not in ("GET", "HEAD")
                    and request.headers.get("origin") != f"http://{host}"
                ):
                    return JSONResponse({"message": "The command origin was rejected."}, 403)
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/") or request.url.path == "/login":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(_, error):
        return JSONResponse({"message": str(error.detail)}, error.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_, error):
        # FastAPI's default response repeats the input, which may be a pairing code.
        message = error.errors()[0]["msg"].removeprefix("Value error, ")
        return JSONResponse({"message": message}, 422)

    @app.exception_handler(ssh.SshError)
    @app.exception_handler(httpx.TransportError)
    @app.exception_handler(httpx.HTTPStatusError)
    @app.exception_handler(Disconnected)
    async def ssh_unavailable(_, error):
        message = (
            str(error)
            if isinstance(error, (ssh.SshError, Disconnected))
            else ("The selected service did not provide a usable response.")
        )
        return JSONResponse({"message": message}, 503)

    @app.exception_handler(ConnectorError)
    @app.exception_handler(Conflict)
    @app.exception_handler(ValueError)
    async def operation_failed(_, error):
        if isinstance(error, ConnectorError):
            status = min(max(error.status, 400), 599)
        elif isinstance(error, Conflict):
            status = 409
        else:
            status = 400
        return JSONResponse({"message": str(error)}, status)

    def target(target_id: UUID, *, include_inactive=False):
        record = state.targets.get(target_id)
        if record is None:
            raise HTTPException(404, "This connection is unavailable.")
        if not include_inactive and record.registration != "enabled":
            raise Conflict("Reconnect this SSH connection from Preferences.")
        return record

    @app.websocket("/api/v1/targets/{target_id}/threads/{thread_id}/terminal")
    async def open_terminal(socket: WebSocket, target_id: UUID, thread_id: str):
        # HTTP middleware does not authorize WebSocket upgrades.
        host = socket.headers.get("host")
        ticket = socket.cookies.get(cookie)
        record = state.active_targets.get(target_id)

        def authorized():
            return (
                record is not None
                and record.direct
                and record == state.active_targets.get(target_id)
                and sessions.get(ticket, 0) > time.monotonic()
            )

        if (
            host not in hosts
            or socket.headers.get("origin") != f"http://{host}"
            or not authorized()
        ):
            await socket.close(code=1008)
            return
        await socket.accept()
        code = 1000
        try:
            async with runtime.remote(record) as remote:
                thread = await record.connector.read(remote, thread_id)
            if not authorized():
                raise Conflict("This session is unavailable.")
            async with terminal.open_terminal(record, thread["workspace"]) as shell:
                await terminal.stream(socket, shell, authorized, runtime.stopping)
        except WebSocketDisconnect:
            return
        except ValueError:
            code = 1008
        except (
            ConnectorError,
            Disconnected,
            Conflict,
            ssh.SshError,
            httpx.HTTPError,
            OSError,
            KeyError,
        ):
            code = 1011
        with suppress(RuntimeError, WebSocketDisconnect):
            await socket.close(code=code)

    @app.post("/api/v1/login")
    async def issue_login(
        request: Request,
        panel: Literal["tools", "terminal"] | None = None,
        instance_id: UUID | None = None,
    ):
        if not native(request):
            raise HTTPException(403, "A local session is required.")
        destination = "/"
        if panel:
            if not assets or not (assets / "index.html").is_file():
                raise HTTPException(503, "Build the web app and start Jet with its web assets.")
            destination = "/panels/tools"
            if panel == "terminal":
                thread = state.threads.get(str(instance_id))
                if not thread:
                    raise HTTPException(404, "Open a workspace thread first.")
                source = target(UUID(thread["target"]))
                if not source.direct:
                    raise HTTPException(403, "Open the terminal directly on the session host.")
                destination = f"/panels/terminal/{source.id}/{quote(thread['id'], safe='')}"
        now = time.monotonic()
        for token in [token for token, (expires, _) in pending_login.items() if expires <= now]:
            pending_login.pop(token)
        key = secrets.token_urlsafe(32)
        pending_login[key] = (now + 120, destination)
        return {"url": f"{origin}/login?key={key}"}

    @app.get("/login")
    async def login(key: str):
        deadline, destination = pending_login.pop(key, (0, "/"))
        if deadline <= time.monotonic():
            raise HTTPException(403, "Generate a fresh Jet login from the terminal.")
        session = secrets.token_urlsafe(32)
        now = time.monotonic()
        for token in [token for token, expires in sessions.items() if expires <= now]:
            sessions.pop(token)
        sessions[session] = now + 86400
        response = RedirectResponse(destination, 303)
        response.set_cookie(cookie, session, httponly=True, samesite="strict", max_age=86400)
        return response

    @app.get("/api/v1/meta")
    async def meta():
        return {"service": "jet", "api_major": 1}

    @app.get("/api/v1/connectors")
    async def connectors():
        return {"items": descriptions()}

    @app.get("/api/v1/targets")
    async def targets(include_inactive: bool = False):
        records = state.targets if include_inactive else state.active_targets
        return {"items": [runtime.public(record) for record in records.values()]}

    @app.post("/api/v1/targets/probe")
    async def probe(settings: SshSettings):
        return (await runtime.probe(settings)).public()

    @app.post("/api/v1/targets/start")
    async def start_target(settings: SshSettings):
        account, hostname = await settings.connector.identity(settings)
        await settings.connector.start(settings)
        observed = await runtime.probe(settings)
        if (observed.account, observed.hostname) != (account, hostname):
            raise Conflict("This connection now resolves to a different account or host.")
        return observed.public()

    @app.post("/api/v1/targets", status_code=201)
    async def add_target(settings: SshSettings):
        record = await runtime.register(settings)
        await sharing.refresh()
        return runtime.public(record)

    @app.patch("/api/v1/targets/{target_id}")
    async def change_target(target_id: UUID, update: ConnectionUpdate):
        current = target(target_id, include_inactive=True)
        changes = update.model_dump(exclude_none=True)
        if update.registration in ("disabled", "detached"):
            if any(owner == target_id for owner, _ in runtime.turns):
                raise Conflict("Finish the active turns on this connection before disconnecting.")
        elif update.registration == "enabled" and not current.peer:
            changes["session_id"] = await runtime.verify(current)
            settings = SshSettings.model_validate(
                current.model_dump(include=set(SshSettings.model_fields))
            )
            observed = await runtime.probe(settings)
            if (observed.account, observed.hostname) != (current.account, current.hostname):
                raise Conflict("This connection now resolves to a different account or host.")
            changes["version"] = observed.version
            current = target(target_id, include_inactive=True)
        if update.registration == "detached":
            changes["share"] = None
        record = state.save_target(current.model_copy(update=changes))
        await sharing.refresh()
        return runtime.public(record)

    @app.get("/api/v1/targets/{target_id}/threads")
    async def threads(target_id: UUID, cursor: str | None = None, archived: bool = False):
        return await runtime.directory(target(target_id), cursor, archived=archived)

    @app.get("/api/v1/targets/{target_id}/models")
    async def models(target_id: UUID, workspace: str | None = None):
        return {"items": await runtime.models(target(target_id), workspace)}

    @app.post("/api/v1/targets/{target_id}/threads")
    async def create_thread(target_id: UUID, body: CreateThread):
        return await runtime.create(
            target(target_id), body.key, body.workspace, body.title, body.model, body.effort
        )

    @app.get("/api/v1/targets/{target_id}/threads/{thread_id}")
    async def history(target_id: UUID, thread_id: str, cursor: str | None = None):
        return await runtime.history(target(target_id), thread_id, cursor)

    @app.get("/api/v1/targets/{target_id}/threads/{thread_id}/preview")
    async def preview(target_id: UUID, thread_id: str, path: str):
        return await runtime.preview(target(target_id), thread_id, path)

    @app.get("/api/v1/targets/{target_id}/threads/{thread_id}/git")
    async def git(target_id: UUID, thread_id: str):
        return await runtime.git(target(target_id), thread_id)

    @app.post("/api/v1/targets/{target_id}/threads/{thread_id}/commands")
    async def command(target_id: UUID, thread_id: str, body: native_routes.ThreadCommand):
        return await runtime.command(target(target_id), thread_id, body.key, body.name, body.text)

    @app.patch("/api/v1/targets/{target_id}/threads/{thread_id}")
    async def settings(target_id: UUID, thread_id: str, body: ThreadSettings):
        changes = body.model_dump(exclude={"revision"}, exclude_unset=True, exclude_none=True)
        if not changes:
            raise HTTPException(400, "Select a thread setting to change.")
        return await runtime.manage(target(target_id), thread_id, changes, body.revision)

    @app.get("/api/v1/targets/{target_id}/threads/{thread_id}/work/{request_id}")
    async def work_report(target_id: UUID, thread_id: str, request_id: UUID):
        return await runtime.work_report(target(target_id), thread_id, request_id)

    @app.post("/api/v1/targets/{target_id}/threads/{thread_id}/turns", status_code=202)
    async def send(target_id: UUID, thread_id: str, body: SendPrompt):
        return await runtime.send(
            target(target_id),
            thread_id,
            body.key,
            body.text,
            body.model,
            body.effort,
            body.attachments,
        )

    @app.put("/api/v1/targets/{target_id}/threads/{thread_id}/files/{digest}/content")
    async def upload(target_id: UUID, thread_id: str, digest: str, request: Request):
        source = target(target_id)
        if not source.peer:
            async with runtime.remote(source) as remote:
                await source.connector.read(remote, thread_id)
        await runtime.upload(source, thread_id, digest, request.stream())
        return {"hash": digest}

    @app.get("/api/v1/targets/{target_id}/threads/{thread_id}/activity")
    async def activity(target_id: UUID, thread_id: str):
        source = target(target_id)
        return await runtime.activity(source, thread_id)

    @app.post("/api/v1/targets/{target_id}/threads/{thread_id}/controls")
    async def controls(target_id: UUID, thread_id: str, body: ControlTurn):
        return await runtime.control(
            target(target_id),
            thread_id,
            body.turn_id,
            body.key,
            body.action,
            text=body.text,
            request_id=body.request_id,
            choice=body.choice,
        )

    @app.get("/api/v1/operations/{key}")
    async def operation(key: UUID):
        record = state.commands.get(str(key))
        if record is None:
            raise HTTPException(404, "Operation reference was not found.")
        resolved = await runtime.reconcile(key, record)
        return {
            name: value
            for name, value in resolved.items()
            if name not in ("fingerprint", "attachment_directory")
        }

    async def host_request(source, action, params):
        """Resolve identity on the host. Paired clients can only use this session's operations."""
        tid = source.id
        thread = params.pop("thread", "")
        if not isinstance(thread, str) or len(thread) > 1024:
            raise ValueError("Invalid thread reference.")
        match action:
            case "directory":
                return await threads(tid, params.get("cursor"), bool(params.get("archived")))
            case "history":
                return await history(tid, thread, params.get("cursor"))
            case "activity":
                return await activity(tid, thread)
            case "command":
                return await command(
                    tid, thread, native_routes.ThreadCommand.model_validate(params)
                )
            case "models":
                return await runtime.models(source, params.get("workspace"))
            case "preview":
                return await preview(tid, thread, params["path"])
            case "git":
                return await git(tid, thread)
            case "work":
                return await work_report(tid, thread, UUID(params["key"]))
            case "manage":
                body = ThreadSettings(**params["changes"], revision=params["revision"])
                return await settings(tid, thread, body)
            case "create":
                return await create_thread(tid, CreateThread.model_validate(params))
            case "send":
                return await send(tid, thread, SendPrompt.model_validate(params))
            case "control":
                body = ControlTurn(action=params.pop("action_name"), **params)
                return await controls(tid, thread, body)
            case "receipt":
                key = UUID(params["key"])
                record = state.commands.get(str(key), {})
                if (record.get("target_id"), record.get("thread_id")) != (str(tid), thread):
                    return {
                        "state": "uncertain",
                        "message": "The host has no receipt for this prompt.",
                    }
                item = await operation(key)
                return {
                    k: v
                    for k, v in item.items()
                    if k in ("state", "message", "turn_id", "output_entry_id")
                }
            case "upload":
                async with runtime.remote(source) as remote:
                    await source.connector.read(remote, thread)

                async def content():
                    yield base64.b64decode(params["content"], validate=True)

                await runtime.upload(source, thread, params["digest"], content())
                return {"hash": params["digest"]}
        raise ValueError("Unknown session operation.")

    sharing = runtime.sharing = Sharing(runtime, port, host_request)
    app.state.sharing = sharing
    app.include_router(sharing.router())
    app.include_router(tool_routes.router(state))
    app.include_router(native_routes.router(runtime))
    if assets is not None:
        app.mount("/assets", StaticFiles(directory=assets / "assets"), name="assets")

        @app.get("/{route:path}")
        async def web(route: str):
            if route.startswith("api/"):
                raise HTTPException(404)
            # Only the full workspace embeds external pages. A site in the
            # browser pane has its own document policy and no Jet credentials.
            policy = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "base-uri 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'none'; "
                f"connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}; "
            )
            if route.startswith("panels/"):
                policy += "img-src 'self' data:; frame-src 'none'"
            else:
                policy += "img-src 'self' data: http: https:; frame-src 'self' http: https:"
            return FileResponse(assets / "index.html", headers={"Content-Security-Policy": policy})

    return app


def listen(path: Path, listener: socket.socket, address):
    try:
        listener.bind(address)
        if listener.family == socket.AF_UNIX:
            path.chmod(0o600)
        listener.listen(128)
        return listener
    except BaseException:
        listener.close()
        raise


@contextmanager
def localhost(state_path: Path, port: int | None):
    """Keep a stable loopback address for each account's local and SSH pairings."""
    path = state_path / "service-port.json"
    if port is None:
        port = State.read(path).get("port")
    try:
        listener = socket.create_server(("127.0.0.1", DEFAULT_PORT if port is None else port))
    except OSError as error:
        if port is not None or error.errno != errno.EADDRINUSE:
            raise
        listener = socket.create_server(("127.0.0.1", 0))
    with listener:
        if port is None:
            State.save(path, {"port": listener.getsockname()[1]})
        yield listener


def main():
    parser = argparse.ArgumentParser(description="Serve Jet connections for this user.")
    parser.add_argument(
        "action",
        nargs="?",
        choices=(
            "serve",
            "login-url",
            "connections",
            "configure-connection",
            "invite",
            "pair",
            "devices",
            "revoke",
            "routes",
        ),
        default="serve",
    )
    parser.add_argument("--web", type=Path, help="Directory containing the Jet web build.")
    parser.add_argument("--port", type=int, help="Override the account's saved loopback port.")
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--connection", type=UUID)
    parser.add_argument("--label")
    parser.add_argument(
        "--server", action="append", help="Jet Server URL. Repeat for multiple relays."
    )
    parser.add_argument("--ssh", help="Optional SSH alias for a paired session.")
    parser.add_argument("--device", type=UUID, help="Device to revoke.")
    parser.add_argument("--registration", choices=("enabled", "disabled", "detached"))
    args = parser.parse_args()
    config = data_directory("XDG_CONFIG_HOME", ".config")
    state_path = data_directory("XDG_STATE_HOME", ".local/state")
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", state_path)) / "jet"
    path = (args.socket or runtime_dir / "service.sock").absolute()
    if args.action != "serve":
        transport = httpx.HTTPTransport(uds=str(path))
        with httpx.Client(transport=transport, timeout=45) as client:
            client.base_url = "http://localhost"
            if args.action == "login-url":
                response = client.post("/api/v1/login")
                response.raise_for_status()
                print(response.json()["url"])
            elif args.action == "connections":
                result = client.get("/api/v1/targets?include_inactive=true").raise_for_status()
                for item in result.json()["items"]:
                    print(
                        item["id"],
                        item["provider"],
                        item["registration"],
                        item["label"],
                        item["active_route"] or "offline",
                    )
            elif args.action in ("invite", "pair", "devices", "revoke", "routes"):
                if not args.connection and args.action != "pair":
                    parser.error("Choose a session with --connection ID.")
                url = f"/api/v1/targets/{args.connection}"
                if args.action == "invite":
                    body = {"servers": args.server} if args.server else {}
                    response = client.post(url + "/invite", json=body)
                elif args.action == "pair":
                    code = (
                        getpass.getpass("Pairing code: ")
                        if sys.stdin.isatty()
                        else sys.stdin.readline()
                    )
                    response = client.post(
                        "/api/v1/pair",
                        json={
                            "code": code.strip(),
                            "name": args.label or socket.gethostname(),
                            "ssh_alias": args.ssh,
                        },
                    )
                elif args.action == "devices":
                    response = client.get(url + "/access")
                elif args.action == "revoke":
                    if not args.device:
                        parser.error("Choose a device with --device ID.")
                    response = client.delete(f"{url}/devices/{args.device}")
                else:
                    response = client.put(
                        url + "/routes", json={"servers": args.server or [], "ssh_alias": args.ssh}
                    )
                if response.is_error:
                    parser.exit(
                        1,
                        response.json().get("message", "Check the session and server settings.")
                        + "\n",
                    )
                result = response.json()
                if args.action == "invite":
                    print(result["code"])
                elif args.action == "devices":
                    for device in result["devices"]:
                        print(device["id"], device["name"])
                elif args.action == "revoke":
                    print("Access revoked.")
                else:
                    print(result["id"], result["label"], *result["routes"])
            elif args.action == "configure-connection":
                changes = ConnectionUpdate(label=args.label, registration=args.registration)
                if args.connection is None or not changes.model_dump(exclude_none=True):
                    parser.error("Supply --connection and either --label or --registration.")
                response = client.patch(
                    f"/api/v1/targets/{args.connection}", json=changes.model_dump(exclude_none=True)
                )
                if response.is_error:
                    parser.exit(
                        1, response.json().get("message", "Connection update failed.") + "\n"
                    )
                record = response.json()
                print(record["id"], record["registration"], record["label"])
        return
    with ExitStack() as resources:
        state = resources.enter_context(State.open(config, state_path))
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if path.exists():
            if not path.is_socket() or path.stat().st_uid != os.getuid():
                parser.error("The local socket path belongs to another application.")
            path.unlink()
        native_listener = listen(path, socket.socket(socket.AF_UNIX), str(path))
        resources.callback(path.unlink, missing_ok=True)
        resources.enter_context(native_listener)
        web_listener = resources.enter_context(localhost(state_path, args.port))
        listeners = [native_listener, web_listener]
        app = application(state, args.web, web_listener.getsockname()[1], path)
        config = uvicorn.Config(app, access_log=False, proxy_headers=False)
        JetServer(config).run(sockets=listeners)


if __name__ == "__main__":
    main()
