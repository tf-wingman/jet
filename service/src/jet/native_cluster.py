"""Translate one saved cluster into the native Inbox contract."""

from contextlib import asynccontextmanager
from uuid import UUID, uuid5

from fastapi import HTTPException

from .cluster import Cluster, client, identity
from .state import Conflict


class NativeCluster:
    def __init__(self, profile: Cluster):
        self.profile = profile

    @asynccontextmanager
    async def connect(self):
        async with client(self.profile, "hangar") as remote:
            meta = await self.read(remote, "meta")
            if identity("hangar", meta) != self.profile.identity:
                raise Conflict("The cluster endpoint reported a different identity.")
            yield remote

    @staticmethod
    async def read(remote, path, *, params=None):
        result = await remote.get(path, params=params)
        return NativeCluster.response(result)

    @staticmethod
    def response(response):
        if not response.is_success:
            try:
                detail = response.json().get("message")
            except ValueError:
                detail = None
            raise HTTPException(
                response.status_code, detail or f"Cluster returned HTTP {response.status_code}."
            )
        return response.json()

    async def get(self, path, *, params=None):
        async with self.connect() as remote:
            return await self.read(remote, path, params=params)

    async def command(self, method, path, body, key, revision=None):
        headers = {"Idempotency-Key": str(key)}
        if revision is not None:
            headers["If-Match"] = revision
        async with self.connect() as remote:
            response = await remote.request(method, path, headers=headers, json=body)
            return self.response(response)

    async def instance(self, native_id: str):
        async with self.connect() as remote:
            result = await remote.get(f"instances/{native_id}")
            return self.record(self.response(result)), result.headers.get("etag")

    async def directory(self, lifecycle: str, cursor: str | None):
        params = {"limit": 50, "lifecycle": lifecycle}
        if cursor:
            params["cursor"] = cursor
        data = await self.get("instances", params=params)
        return [self.record(item) for item in data["items"]], data["next_cursor"]

    async def list(self, path):
        items = []
        cursor = None
        async with self.connect() as remote:
            while True:
                params = {"limit": 100}
                if cursor:
                    params["cursor"] = cursor
                page = await self.read(remote, path, params=params)
                items.extend(page["items"])
                cursor = page["next_cursor"]
                if not cursor:
                    return items

    def record(self, instance):
        return {
            "id": instance["id"],
            "target": str(self.profile.id),
            "title": instance["label"],
            "workspace": instance["workspace"],
            "archived": bool(instance.get("ended_at")),
            "cluster_instance": instance,
            "cluster_url": f"cluster:{self.profile.id}",
        }

    def reference(self, id: str):
        return str(uuid5(self.profile.id, id))

    def catalog_id(self, id: str):
        return f"{self.profile.id}:{id}"

    def original(self, id: str) -> str:
        prefix = f"{self.profile.id}:"
        if not id.startswith(prefix):
            raise Conflict("Select a template and tool from the same cluster as the node.")
        return str(UUID(id[len(prefix) :]))
