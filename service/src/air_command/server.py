"""Air Command's per-user connection service and same-origin web server."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import time
from contextlib import ExitStack, asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.staticfiles import StaticFiles

from . import cluster as wingman
from . import native as native_routes
from . import ssh
from .attachments import Attachment
from .codex import CodexDisconnected, CodexError
from .migration import import_profile
from .opencode import OpenCodeError
from .runtime import Runtime, host_identity
from .state import Conflict, ConnectionUpdate, SshSettings, State, data_directory

DEFAULT_PORT = 58426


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
    *,
    wingman_enabled=True,
    legacy_port: int | None = None,
):
    clusters = (
        wingman.Clusters(state.connections_file.parent, state.journal_file.parent)
        if wingman_enabled
        else None
    )
    runtime = Runtime(state, clusters)
    origin = f"http://127.0.0.1:{port}"
    hosts = {
        f"{name}:{listen_port}"
        for name in ("127.0.0.1", "localhost")
        for listen_port in (port, legacy_port)
        if listen_port
    }
    native_server = str(socket_path)
    pending_login = {}
    sessions = {}

    @asynccontextmanager
    async def lifespan(_):
        yield
        tasks = list(runtime.jobs)
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def native(request):
        server = request.scope.get("server")
        return bool(server and server[0] == native_server and server[1] is None)

    @app.middleware("http")
    async def authorize(request, call_next):
        is_native = native(request)
        if not is_native:
            if request.url.path.startswith("/native/"):
                return JSONResponse({"message": "This API requires the local socket."}, 403)
            host = request.headers.get("host")
            if host not in hosts:
                return JSONResponse({"message": "Use the local Air Command address."}, 403)
            if request.url.path.startswith("/api/"):
                deadline = sessions.get(request.cookies.get("air_command_session"), 0)
                if deadline <= time.monotonic():
                    return JSONResponse({"message": "Sign in to Air Command first."}, 401)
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

    @app.exception_handler(ssh.SshError)
    @app.exception_handler(httpx.TransportError)
    @app.exception_handler(httpx.HTTPStatusError)
    @app.exception_handler(CodexDisconnected)
    async def ssh_unavailable(_, error):
        message = (
            str(error)
            if isinstance(error, (ssh.SshError, CodexDisconnected))
            else ("The selected service did not provide a usable response.")
        )
        return JSONResponse({"message": message}, 503)

    @app.exception_handler(OpenCodeError)
    @app.exception_handler(CodexError)
    @app.exception_handler(Conflict)
    @app.exception_handler(ValueError)
    async def operation_failed(_, error):
        if isinstance(error, OpenCodeError):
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

    @app.post("/api/v1/login")
    async def issue_login(request: Request):
        if not native(request):
            raise HTTPException(403, "A local session is required.")
        now = time.monotonic()
        for token in [token for token, expires in pending_login.items() if expires <= now]:
            pending_login.pop(token)
        key = secrets.token_urlsafe(32)
        pending_login[key] = now + 120
        return {"url": f"{origin}/login?key={key}"}

    @app.get("/login")
    async def login(key: str):
        deadline = pending_login.pop(key, 0)
        if deadline <= time.monotonic():
            raise HTTPException(403, "Generate a fresh Air Command login from the terminal.")
        session = secrets.token_urlsafe(32)
        now = time.monotonic()
        for token in [token for token, expires in sessions.items() if expires <= now]:
            sessions.pop(token)
        sessions[session] = now + 86400
        response = RedirectResponse("/", 303)
        response.set_cookie(
            "air_command_session", session, httponly=True, samesite="strict", max_age=86400
        )
        return response

    @app.get("/api/v1/meta")
    async def meta():
        return {"service": "air_command", "api_major": 1}

    @app.get("/api/v1/targets")
    async def targets(include_inactive: bool = False):
        records = state.targets if include_inactive else state.active_targets
        return {"items": [record.public() for record in records.values()]}

    @app.post("/api/v1/targets/probe")
    async def probe(settings: SshSettings):
        return (await runtime.probe(settings)).public()

    @app.post("/api/v1/targets/start")
    async def start_target(settings: SshSettings):
        account, hostname = await host_identity(settings.alias)
        command = (
            "codex app-server daemon start"
            if settings.provider == "codex"
            else "opencode service start"
        )
        try:
            await ssh.command(settings.alias, command)
        except ssh.SshError as error:
            raise ssh.SshError("The selected coding runtime did not confirm startup.") from error
        observed = await runtime.probe(settings)
        if (observed.account, observed.hostname) != (account, hostname):
            raise Conflict("This SSH alias now resolves to a different account or host.")
        return observed.public()

    @app.post("/api/v1/targets", status_code=201)
    async def add_target(settings: SshSettings):
        remote = await runtime.probe(settings)
        return state.add(remote).public()

    @app.patch("/api/v1/targets/{target_id}")
    async def change_target(target_id: UUID, update: ConnectionUpdate):
        current = target(target_id, include_inactive=True)
        changes = update.model_dump(exclude_none=True)
        if update.registration in ("disabled", "detached"):
            if any(owner == target_id for owner, _ in runtime.turns):
                raise Conflict("Finish the active turns on this connection before disconnecting.")
        elif update.registration == "enabled":
            settings = SshSettings.model_validate(
                current.model_dump(include=set(SshSettings.model_fields))
            )
            observed = await runtime.probe(settings)
            if (observed.account, observed.hostname) != (current.account, current.hostname):
                raise Conflict("This SSH alias now resolves to a different account or host.")
            changes["version"] = observed.version
            current = target(target_id, include_inactive=True)
        return state.save_target(current.model_copy(update=changes)).public()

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
        if clusters:
            await clusters.require_independent(source, thread_id)
        async with runtime.remote(source) as remote:
            if source.provider == "codex":
                await remote.read_thread(thread_id)
            else:
                await remote.read_session(thread_id)
        await runtime.files.put(source, thread_id, digest, request.stream())
        return {"hash": digest}

    @app.get("/api/v1/targets/{target_id}/threads/{thread_id}/activity")
    async def activity(target_id: UUID, thread_id: str):
        source = target(target_id)
        turn = runtime.active_turn(source, thread_id)
        if turn is None:
            return {"state": "idle", "reply": "", "decisions": []}
        return {
            "state": turn["state"],
            "turn_id": turn.get("turn_id"),
            "reply": turn["reply"],
            "actions": ["interrupt", "steer"]
            if source.provider == "codex" and turn.get("turn_id")
            else [],
            "decisions": [
                {"id": decision["id"], "prompt": decision["prompt"]}
                for decision in turn["decisions"].values()
                if not decision.get("submitting")
            ],
        }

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

    app.include_router(native_routes.router(runtime))
    if clusters is not None:
        app.include_router(wingman.router(clusters))

    if assets is not None:
        app.mount("/assets", StaticFiles(directory=assets / "assets"), name="assets")

        @app.get("/config.js")
        async def web_config():
            return FileResponse(assets / "config.js")

        @app.get("/{route:path}")
        async def web(route: str):
            if route.startswith("api/"):
                raise HTTPException(404)
            return FileResponse(assets / "index.html")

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


def main():
    parser = argparse.ArgumentParser(description="Serve Air Command connections for this user.")
    parser.add_argument(
        "action",
        nargs="?",
        choices=("serve", "login-url", "connections", "configure-connection", "import-wingman"),
        default="serve",
    )
    parser.add_argument("--legacy-config", type=Path)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--web", type=Path, help="Directory containing the Air Command web build.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--legacy-port", type=int, help="Also serve the previous Coding origin.")
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--without-wingman", action="store_true")
    parser.add_argument("--connection", type=UUID)
    parser.add_argument("--label")
    parser.add_argument("--registration", choices=("enabled", "disabled", "detached"))
    args = parser.parse_args()
    config = data_directory("XDG_CONFIG_HOME", ".config")
    state_path = data_directory("XDG_STATE_HOME", ".local/state")
    runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", state_path)) / "air-command"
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
                for endpoint in ("targets", "clusters"):
                    result = client.get(f"/api/v1/{endpoint}?include_inactive=true")
                    if endpoint == "clusters" and result.status_code == 404:
                        continue
                    for item in result.raise_for_status().json()["items"]:
                        print(item["id"], item["provider"], item["registration"], item["label"])
            elif args.action == "configure-connection":
                changes = ConnectionUpdate(label=args.label, registration=args.registration)
                if args.connection is None or not changes.model_dump(exclude_none=True):
                    parser.error("Supply --connection and either --label or --registration.")
                for endpoint in ("targets", "clusters"):
                    response = client.patch(
                        f"/api/v1/{endpoint}/{args.connection}",
                        json=changes.model_dump(exclude_none=True),
                    )
                    if response.status_code != 404:
                        if response.is_error:
                            parser.exit(
                                1,
                                response.json().get("message", "Connection update failed.") + "\n",
                            )
                        record = response.json()
                        print(record["id"], record["registration"], record["label"])
                        break
                else:
                    parser.error("The saved connection was not found.")
            else:
                legacy = (
                    args.legacy_config
                    or data_directory("XDG_CONFIG_HOME", ".config").with_name("wingman")
                    / "clients.toml"
                )
                print(
                    json.dumps(
                        import_profile(client, legacy, args.profile, preview=args.preview), indent=2
                    )
                )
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
        web_listener = resources.enter_context(
            listen(path, socket.socket(socket.AF_INET), ("127.0.0.1", args.port))
        )
        listeners = [native_listener, web_listener]
        if args.legacy_port is not None and args.legacy_port != args.port:
            listeners.append(
                resources.enter_context(
                    listen(path, socket.socket(socket.AF_INET), ("127.0.0.1", args.legacy_port))
                )
            )
        app = application(
            state,
            args.web,
            args.port,
            path,
            wingman_enabled=not args.without_wingman,
            legacy_port=args.legacy_port,
        )
        config = uvicorn.Config(app, access_log=False, proxy_headers=False)
        uvicorn.Server(config).run(sockets=listeners)


if __name__ == "__main__":
    main()
