"""Owner-only tool management. Never forwarded over paired session links."""

from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..state import State
from . import host
from .library import Library, Name, Store
from .sync import synchronize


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

    @api.get("/{target_id}/credentials")
    async def credentials(target_id: UUID):
        return await host.request(active(target_id), "credentials")

    @api.get("/{target_id}/inventory")
    async def inventory(target_id: UUID):
        return await host.request(active(target_id), "inventory")

    @api.get("/{target_id}/status")
    async def status(target_id: UUID):
        return await synchronize(store.load(), active(target_id), inspect=True)

    @api.post("/{target_id}/sync")
    async def sync(target_id: UUID):
        return await synchronize(store.load(), active(target_id))

    @api.put("/{target_id}/credentials/{name}")
    async def write(target_id: UUID, name: Name, secret: Credential):
        return await host.request(active(target_id), "credentials", name=name, value=secret.value)

    @api.delete("/{target_id}/credentials/{name}")
    async def delete(target_id: UUID, name: Name):
        return await host.request(active(target_id), "credentials", name=name)

    return api
