"""OpenCode v2 sessions on an existing local or remote server."""

import json
from contextlib import asynccontextmanager, nullcontext
from urllib.parse import quote
from uuid import UUID

import httpx

from ... import ssh
from ...attachments import describe_attachments
from ..base import ConnectorError


class OpenCodeError(ConnectorError):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class OpenCode:
    def __init__(self, client: httpx.AsyncClient, version: str):
        self.client = client
        self.jet_tools = {}
        self.version = version

    @classmethod
    @asynccontextmanager
    async def connect(cls, alias: str | None, port: int, password: str):
        if not 1 <= port <= 65535:
            raise ValueError("Enter the OpenCode loopback port on the remote host.")
        if not password:
            raise ValueError("The OpenCode service password is required.")
        async with (
            (
                ssh.forward(alias, f"127.0.0.1:{port}") if alias is not None else nullcontext()
            ) as socket,
            httpx.AsyncClient(
                base_url="http://localhost" if socket else f"http://127.0.0.1:{port}",
                transport=httpx.AsyncHTTPTransport(uds=str(socket)) if socket else None,
                auth=("opencode", password),
                follow_redirects=False,
                trust_env=False,
                timeout=15,
            ) as client,
        ):
            info = cls(client, "")
            version = (await info.request("GET", "/api/info")).get("version", "")
            if not version.removeprefix("v").startswith("2."):
                raise OpenCodeError(502, "The remote server did not report an OpenCode 2.x API.")
            info.version = version
            yield info

    @staticmethod
    def check(response: httpx.Response):
        if response.is_success:
            return
        if response.status_code == 401:
            raise OpenCodeError(401, "The OpenCode service rejected its password.")
        raise OpenCodeError(response.status_code, f"OpenCode returned HTTP {response.status_code}.")

    async def request(self, method: str, path: str, **options):
        response = await self.client.request(method, path, **options)
        self.check(response)
        return response.json() if response.content else None

    @staticmethod
    def session_path(session_id: str):
        if not session_id.startswith("ses_"):
            raise ValueError("The OpenCode session ID is invalid.")
        return "/api/session/" + quote(session_id, safe="")

    async def list_sessions(self, cursor=None, *, limit=50):
        params = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        return await self.request("GET", "/api/session", params=params)

    async def read_session(self, session_id: str):
        data = (await self.request("GET", self.session_path(session_id)))["data"]
        if data.get("id") != session_id:
            raise OpenCodeError(502, "OpenCode returned a different session.")
        return data

    async def rename(self, session_id: str, title: str):
        await self.request("PATCH", self.session_path(session_id), json={"title": title})
        return await self.read_session(session_id)

    async def switch_model(self, session_id: str, model: str):
        await self.request(
            "POST", f"{self.session_path(session_id)}/model", json={"model": model_reference(model)}
        )

    async def list_messages(self, session_id: str, cursor=None, *, limit=50):
        params = {"limit": limit, **({"cursor": cursor} if cursor else {"order": "desc"})}
        return await self.request("GET", f"{self.session_path(session_id)}/message", params=params)

    async def list_models(self, workspace: str | None = None):
        params = {"location[directory]": workspace} if workspace else {}
        return (await self.request("GET", "/api/model", params=params))["data"]

    async def create(self, cwd: str, label: str, key: UUID, model: dict | None = None):
        session_id = "ses_" + key.hex
        body = {"id": session_id, "title": label, "location": {"directory": cwd}}
        if model is not None:
            body["model"] = model
        session = (await self.request("POST", "/api/session", json=body))["data"]
        if session.get("id") != session_id or session.get("location", {}).get("directory") != cwd:
            raise OpenCodeError(409, "OpenCode returned a different session or workspace.")
        return session

    async def prompt(self, session_id: str, text: str, key: UUID, *, resume=True, attachments=()):
        body = {"id": "msg_" + key.hex, "text": text, "resume": resume, "delivery": "steer"}
        if attachments:
            body["text"] = "\n\n".join(
                part for part in (text, describe_attachments(attachments)) if part
            )
            body["files"] = [{"uri": path.as_uri(), "name": name} for path, name in attachments]
        receipt = (
            await self.request("POST", f"{self.session_path(session_id)}/prompt", json=body)
        )["data"]
        if receipt.get("id") != body["id"]:
            raise OpenCodeError(502, "OpenCode returned a different input receipt.")
        return receipt

    async def inbox(self, session_id: str):
        return (await self.request("GET", f"{self.session_path(session_id)}/inbox"))["data"]

    async def active_sessions(self):
        sessions = (await self.request("GET", "/api/session/active"))["data"]
        if not isinstance(sessions, dict):
            raise OpenCodeError(502, "OpenCode returned an invalid active session directory.")
        return sessions

    async def active(self, session_id: str):
        return session_id in await self.active_sessions()

    async def decisions(self, session_id: str, kind: str):
        if kind not in ("permission", "form"):
            raise ValueError("Unknown OpenCode decision kind.")
        try:
            return (await self.request("GET", f"{self.session_path(session_id)}/{kind}"))["data"]
        except OpenCodeError as error:
            if kind != "form" or error.status not in (404, 405, 501):
                raise
            return []

    async def answer(self, session_id: str, kind: str, decision_id: str, response: dict):
        if kind not in ("permission", "form"):
            raise ValueError("Unknown OpenCode decision kind.")
        path = f"{self.session_path(session_id)}/{kind}/{quote(decision_id, safe='')}/reply"
        return await self.request("POST", path, json=response)

    async def events(self):
        """The stream is volatile. Callers reconcile state and history on each reconnect."""
        async with self.client.stream("GET", "/api/event", timeout=None) as response:
            self.check(response)
            lines = []
            size = 0
            async for line in response.aiter_lines():
                if not line:
                    if lines:
                        yield json.loads("\n".join(lines))
                        lines.clear()
                        size = 0
                elif line.startswith("data:"):
                    size += len(line)
                    if size > 1024 * 1024:
                        raise OpenCodeError(502, "An OpenCode event exceeded the size limit.")
                    lines.append(line[5:].removeprefix(" "))


def model_reference(model: str):
    provider, delimiter, name = model.partition("/")
    if not delimiter or not provider or not name:
        raise ValueError("Choose an OpenCode model with a provider and a model ID.")
    return {"providerID": provider, "id": name}
