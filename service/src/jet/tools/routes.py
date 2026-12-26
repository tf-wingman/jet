"""Owner-only tool management. Never forwarded over paired session links."""

from fastapi import APIRouter

from ..state import State
from .library import Library, Store


def router(state: State):
    api = APIRouter(prefix="/api/v1/tools")
    store = Store(state)

    @api.get("")
    async def library():
        return store.load()

    @api.put("")
    async def replace(draft: Library):
        return store.save(draft)

    return api
