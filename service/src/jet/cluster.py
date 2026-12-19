"""Optional Wingman API integration and native-thread ownership checks."""

import asyncio
import re
import ssl
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .state import Conflict, ConnectionUpdate, Registration, State, Target

_UUID = r"[0-9a-fA-F-]{36}"
_INSTANCE = rf"instances/{_UUID}"
_TURN = rf"{_INSTANCE}/turns/{_UUID}"
_PATTERNS = {
    "hangar": {
        "GET": rf"(meta|nodes|groups|templates|harnesses|coding-tools|instances|{_INSTANCE}(?:/coding|/events)?|{_TURN}(?:/work)?|conversations/{_UUID}/entries)",
        "POST": rf"(instances|{_INSTANCE}/turns|{_TURN}/(steer|interrupt|requests/{_UUID}/answer))",
        "PATCH": rf"{_INSTANCE}/settings",
    },
    "formation": {
        "GET": rf"(meta|projects/{_UUID}/requests(?:/{_UUID})?|tasks/{_UUID}(?:/questions|/entries)?)",
        "POST": rf"(projects/{_UUID}/requests|tasks/{_UUID}/(entries|stops|resumptions))",
    },
    "file_store": {"GET": r"meta", "PUT": r"files/[0-9a-f]{64}/content"},
}
_REQUEST_HEADERS = ("content-type", "idempotency-key", "if-match", "last-event-id")
_RESPONSE_HEADERS = ("content-type", "etag", "retry-after", "cache-control")


class ClusterSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=100)
    hangar: str
    formation: str | None = None
    file_store: str | None = None
    ca_file: Path | None = None

    @field_validator("hangar", "formation", "file_store")
    @classmethod
    def api_url(cls, value):
        if value is None:
            return None
        parsed = urlsplit(value)
        localhost = parsed.hostname in ("127.0.0.1", "::1", "localhost")
        allowed_scheme = parsed.scheme == "https" or parsed.scheme == "http" and localhost
        if not (
            parsed.hostname
            and allowed_scheme
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and "\\" not in value
            and all(ord(char) > 32 for char in value)
            and all(part not in (".", "..") for part in parsed.path.split("/"))
        ):
            raise ValueError("Use an HTTPS service URL or a loopback development endpoint.")
        return value.rstrip("/")


class Cluster(ClusterSettings):
    id: UUID
    identity: str
    services: dict[str, str]
    legacy_endpoints: list[str] = Field(default_factory=list)
    deployment: str | None = None
    registration: Registration = "enabled"

    def public(self):
        return {
            "id": str(self.id),
            "identity": self.identity,
            "label": self.label,
            "provider": "wingman",
            "formation": self.formation is not None,
            "file_store": self.file_store is not None,
            "legacy_endpoints": [self.hangar, *self.legacy_endpoints],
            "deployment": self.deployment,
            "registration": self.registration,
        }


def identity(service: str, metadata: dict):
    if metadata.get("service") != service or metadata.get("api_major") != 1:
        raise Conflict(f"The endpoint did not report {service} API 1.")
    result = (metadata.get("cluster") or metadata.get("deployment") or {}).get("id")
    if not result:
        raise Conflict(f"The {service} endpoint has no deployment identity.")
    return result


def same_account(target: Target, member: dict):
    names = (target.hostname, target.alias.rsplit("@", 1)[-1])
    short = member["host"].lower().split(".")[0]
    return member["user"] == target.account and any(
        short == name.lower().split(".")[0] for name in names
    )


@asynccontextmanager
async def client(settings: ClusterSettings, service: str):
    base = getattr(settings, service)
    if base is None:
        raise HTTPException(404, "This cluster service is not configured.")
    context = ssl.create_default_context(cafile=settings.ca_file)
    async with httpx.AsyncClient(
        base_url=base + "/", verify=context, trust_env=False, follow_redirects=False, timeout=15
    ) as upstream:
        yield upstream


class Clusters:
    def __init__(self, config: Path, data: Path):
        self.config = config / "clusters.json"
        self.ownership_file = data / "managed-bindings.json"
        self.membership_file = data / "cluster-members.json"
        self.records = {
            UUID(key): Cluster.model_validate(record)
            for key, record in State.read(self.config).items()
        }
        self.bindings = State.read(self.ownership_file)
        self.members = State.read(self.membership_file)
        self.lock = asyncio.Lock()

    @property
    def active(self):
        return {
            key: value for key, value in self.records.items() if value.registration == "enabled"
        }

    def save_cluster(self, cluster: Cluster):
        records = {**self.records, cluster.id: cluster}
        State.save(
            self.config,
            {str(key): record.model_dump(mode="json") for key, record in records.items()},
        )
        self.records = records
        return cluster

    async def probe(self, settings: ClusterSettings):
        services = {}
        deployment = None
        for service in _PATTERNS:
            if getattr(settings, service) is not None:
                async with client(settings, service) as upstream:
                    result = (await upstream.get("meta")).raise_for_status().json()
                    services[service] = identity(service, result)
                    if service == "hangar":
                        deployment = result.get("deployment", {}).get("id")
        return Cluster(
            **settings.model_dump(),
            id=uuid4(),
            identity=services["hangar"],
            services=services,
            deployment=deployment,
        )

    async def add(self, settings: ClusterSettings):
        cluster = await self.probe(settings)
        async with self.lock:
            for existing in self.records.values():
                if existing.identity != cluster.identity:
                    continue
                if existing.registration != "detached":
                    raise Conflict("This Wingman cluster is already connected.")
                cluster = cluster.model_copy(
                    update={"id": existing.id, "legacy_endpoints": existing.legacy_endpoints}
                )
                break
            # Set the ownership index before the connection becomes selectable.
            await self.refresh(cluster)
            return self.save_cluster(cluster)

    async def refresh(self, cluster: Cluster):
        known = self.bindings.get(str(cluster.id), {})
        updated = dict(known)
        observed = {}
        async with client(cluster, "hangar") as upstream:
            metadata = (await upstream.get("meta")).raise_for_status().json()
            if identity("hangar", metadata) != cluster.identity:
                raise Conflict("The cluster endpoint reported a different identity.")
            members = []
            node_accounts = {}
            cursor = None
            while True:
                params = {"limit": 100}
                if cursor:
                    params["cursor"] = cursor
                nodes = (await upstream.get("nodes", params=params)).raise_for_status().json()
                node_accounts.update((node["id"], node["ssh"]) for node in nodes["items"])
                members.extend(node["ssh"] for node in nodes["items"])
                cursor = nodes.get("next_cursor")
                if not cursor:
                    break
            for lifecycle in ("open", "ended"):
                cursor = None
                while True:
                    params = {"lifecycle": lifecycle, "limit": 100}
                    if cursor:
                        params["cursor"] = cursor
                    page = (
                        (await upstream.get("instances", params=params)).raise_for_status().json()
                    )
                    for row in page["items"]:
                        native = row.get("thread_ref")
                        if native:
                            account = node_accounts.get(row["node"]["id"])
                            if account:
                                key = f"{row['connector']}:{native}"
                                observed.setdefault(key, {})[row["id"]] = account
                    cursor = page.get("next_cursor")
                    if not cursor:
                        break
        for key, instances in observed.items():
            prior = updated.get(key)
            if isinstance(prior, dict):
                instances = {**prior, **instances}
            updated[key] = instances
        if updated != known or str(cluster.id) not in self.bindings:
            records = {**self.bindings, str(cluster.id): updated}
            State.save(self.ownership_file, records)
            self.bindings = records
        if members != self.members.get(str(cluster.id)):
            records = {**self.members, str(cluster.id): members}
            State.save(self.membership_file, records)
            self.members = records

    def owned(self, target: Target, native_id: str):
        key = f"{target.provider}:{native_id}"
        for cluster, records in self.bindings.items():
            binding = records.get(key)
            if binding:
                # Older records know only the instance ID. Narrow them by known membership.
                accounts = (
                    binding.values() if isinstance(binding, dict) else self.members.get(cluster)
                )
                if accounts is None or any(same_account(target, account) for account in accounts):
                    return True
        return False

    async def require_independent(self, target: Target, native_id: str):
        if self.owned(target, native_id):
            raise Conflict("Open this managed thread through its Wingman cluster.")
        async with self.lock:
            for record in self.active.values():
                members = self.members.get(str(record.id), [])
                shared_host = any(same_account(target, member) for member in members)
                if shared_host:
                    try:
                        await self.refresh(record)
                    except (httpx.HTTPError, OSError) as error:
                        raise Conflict(
                            "Cluster ownership could not be verified. Try again after reconnecting."
                        ) from error
            if self.owned(target, native_id):
                raise Conflict("Open this managed thread through its Wingman cluster.")


def router(clusters: Clusters):
    api = APIRouter(prefix="/api/v1/clusters")

    @api.get("")
    async def directory(include_inactive: bool = False):
        records = clusters.records if include_inactive else clusters.active
        return {"items": [cluster.public() for cluster in records.values()]}

    @api.post("", status_code=201)
    async def add(settings: ClusterSettings):
        return (await clusters.add(settings)).public()

    @api.post("/probe")
    async def probe(settings: ClusterSettings):
        return (await clusters.probe(settings)).public()

    @api.patch("/{cluster_id}")
    async def change_cluster(cluster_id: UUID, update: ConnectionUpdate):
        async with clusters.lock:
            current = clusters.records.get(cluster_id)
            if current is None:
                raise HTTPException(404, "The saved cluster is unavailable.")
            if update.registration == "enabled":
                await clusters.refresh(current)
            return clusters.save_cluster(
                current.model_copy(update=update.model_dump(exclude_none=True))
            ).public()

    @api.post("/{cluster_id}/legacy-endpoints")
    async def verify_legacy_endpoint(cluster_id: UUID, settings: ClusterSettings):
        existing = clusters.records.get(cluster_id)
        if existing is None:
            raise HTTPException(404, "The saved cluster is unavailable.")
        observed = await clusters.probe(settings)
        if observed.identity != existing.identity:
            raise Conflict("The legacy endpoint belongs to another cluster.")
        async with clusters.lock:
            existing = clusters.records[cluster_id]
            aliases = [
                endpoint for endpoint in existing.legacy_endpoints if endpoint != observed.hangar
            ]
            if observed.hangar != existing.hangar:
                aliases.append(observed.hangar)
            updated = existing.model_copy(
                update={
                    "legacy_endpoints": aliases,
                    "deployment": observed.deployment or existing.deployment,
                }
            )
            clusters.save_cluster(updated)
        return updated.public()

    @api.api_route("/{cluster_id}/{service}/{path:path}", methods=["GET", "POST", "PATCH", "PUT"])
    async def forward(cluster_id: UUID, service: str, path: str, request: Request):
        cluster = clusters.active.get(cluster_id)
        if cluster is None:
            raise HTTPException(404, "The saved cluster is unavailable.")
        pattern = _PATTERNS.get(service, {}).get(request.method)
        if not pattern or not re.fullmatch(pattern, path):
            raise HTTPException(404, "This route is outside the coding integration.")
        context = client(cluster, service)
        upstream = await context.__aenter__()
        try:
            metadata = (await upstream.get("meta")).raise_for_status().json()
            if identity(service, metadata) != cluster.services[service]:
                raise Conflict("The cluster endpoint reported a different identity.")
            headers = {
                name: request.headers[name] for name in _REQUEST_HEADERS if name in request.headers
            }
            if request.method == "GET":
                body = None
            elif request.method == "PUT":
                body = request.stream()
            else:
                body = await request.body()
            command = upstream.build_request(
                request.method,
                path,
                params=list(request.query_params.multi_items()),
                headers=headers,
                content=body,
            )
            response = await upstream.send(command, stream=True)
        except BaseException:
            await context.__aexit__(None, None, None)
            raise
        headers = {
            name: response.headers[name] for name in _RESPONSE_HEADERS if name in response.headers
        }
        if response.headers.get("content-type", "").startswith("text/event-stream"):

            async def stream():
                try:
                    async for chunk in response.aiter_bytes():
                        yield chunk
                finally:
                    await context.__aexit__(None, None, None)

            return StreamingResponse(stream(), headers=headers, status_code=response.status_code)
        try:
            content = await response.aread()
            return Response(content, headers=headers, status_code=response.status_code)
        finally:
            await context.__aexit__(None, None, None)

    return api
