"""HTTP routes for finalized and independent batch panel results."""

from fastapi import APIRouter, Depends

from . import panel_service
from .auth import require_token

router = APIRouter(prefix="/v1/panel", dependencies=[Depends(require_token)])


@router.get("")
async def get_panel() -> dict:
    return await panel_service.finalized_windows()


@router.get("/batch")
def get_panel_batch() -> dict:
    return panel_service.batch_windows()
