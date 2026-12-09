"""HTTP routes for explicit seats, with transaction helpers re-exported for bookings."""

from typing import Any

from fastapi import APIRouter, Depends

from . import seat_service
from .auth import current_user
from .seat_repository import assign_automatically, assign_chosen, explicit_seats_enabled, places_of

router = APIRouter(tags=["seats"], dependencies=[Depends(current_user)])


@router.get("/v1/features")
async def features() -> dict[str, bool]:
    return await seat_service.features()


@router.get("/v1/categories/{category_id}/seats")
async def list_seats(category_id: str) -> dict[str, Any]:
    return await seat_service.list_seats(category_id)
