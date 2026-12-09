"""HTTP routes for events, categories and staff sales controls."""

from typing import Any

from fastapi import APIRouter, Depends

from . import catalog_service
from .auth import current_user, staff_user

router = APIRouter(tags=["catalog"], dependencies=[Depends(current_user)])


@router.get("/v1/events")
async def list_events() -> dict[str, Any]:
    return await catalog_service.list_events()


@router.get("/v1/events/{performance_id}/categories")
async def list_categories(performance_id: str) -> dict[str, Any]:
    return await catalog_service.list_categories(performance_id)


@router.post("/v1/categories/{category_id}/close-sales", dependencies=[Depends(staff_user)])
async def close_sales(category_id: str) -> dict[str, Any]:
    return await catalog_service.set_sales(category_id, False)


@router.post("/v1/categories/{category_id}/open-sales", dependencies=[Depends(staff_user)])
async def open_sales(category_id: str) -> dict[str, Any]:
    return await catalog_service.set_sales(category_id, True)
