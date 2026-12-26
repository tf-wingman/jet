"""Owner-only tool management. Never forwarded over paired session links."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..ssh import SshError
from ..state import Conflict, State
from . import host
from .library import Lane, Library, Name, Store
from .sync import pending, synchronize


class Credential(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(min_length=1, max_length=8192, pattern=r"^[^\x00\r\n]+$", repr=False)


def router(state: State):
    api = APIRouter(prefix="/api/v1/tools")
    store = Store(state)

    def active(target_id):
        target = state.active_targets.get(target_id)
        if not target:
            raise HTTPException(404, "This connection is unavailable.")
        return target

    @api.get("")
    async def library():
        return store.load()

    @api.put("")
    async def replace(draft: Library):
        return store.save(draft)

    @api.get("/pending")
    async def changes():
        return {"profiles": [target.id for target in pending(store)]}

    @api.post("/sync")
    async def publish():
        capacity = asyncio.Semaphore(4)

        async def update(target):
            async with capacity:
                label = f"{target.account}@{target.hostname} · {target.connector.name}"
                try:
                    result = await synchronize(store, target)
                except Conflict, SshError, OSError, ValueError:
                    return {"id": target.id, "label": label, "synced": False}
                return {
                    "id": target.id,
                    "label": label,
                    "synced": True,
                    "missing": result["missing"],
                }

        return {"profiles": await asyncio.gather(*(update(target) for target in pending(store)))}

    @api.get("/{target_id}/credentials")
    async def credentials(target_id: UUID):
        return await host.request(active(target_id), "credentials")

    @api.get("/{target_id}/inventory")
    async def inventory(target_id: UUID):
        return await host.request(active(target_id), "inventory")

    @api.get("/{target_id}/inventory/skills/{name}")
    async def skill(target_id: UUID, name: str):
        result = await host.request(active(target_id), "skill", name=name)
        if result["content"] is None:
            raise HTTPException(
                422, "Choose a regular UTF-8 SKILL.md up to 320 KB or load a file from this device."
            )
        return result

    @api.get("/{target_id}/lanes")
    async def lanes(target_id: UUID):
        target = active(target_id)
        tools = store.load().for_session(target.session_id)
        assigned = [tool.name for tool in tools if isinstance(tool, Lane)]
        return await host.request(target, "lanes", assigned=assigned)

    @api.get("/{target_id}/status")
    async def status(target_id: UUID):
        return await synchronize(store, active(target_id), inspect=True)

    @api.post("/{target_id}/sync")
    async def sync(target_id: UUID):
        return await synchronize(store, active(target_id))

    @api.put("/{target_id}/credentials/{name}")
    async def write(target_id: UUID, name: Name, secret: Credential):
        return await host.request(active(target_id), "credentials", name=name, value=secret.value)

    @api.delete("/{target_id}/credentials/{name}")
    async def delete(target_id: UUID, name: Name):
        return await host.request(active(target_id), "credentials", name=name)

    return api
