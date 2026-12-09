"""Staff HTTP routes for returned seats and DPC waitlist assignments."""

from typing import Annotated

from fastapi import APIRouter, Depends

from . import waitlist_service
from .auth import staff_user

router = APIRouter(tags=["waitlist"], dependencies=[Depends(staff_user)])


@router.post("/v1/staff/tickets/{ticket_id}/return", status_code=202)
async def return_ticket(ticket_id: str, _: Annotated[dict, Depends(staff_user)]) -> dict:
    return await waitlist_service.return_ticket(ticket_id)


@router.post("/v1/staff/waitlist/reserves/{reserve_id}/fulfill")
async def fulfill(reserve_id: str, _: Annotated[dict, Depends(staff_user)]) -> dict:
    return await waitlist_service.fulfill(reserve_id)


@router.get("/v1/staff/waitlist/reserves/{reserve_id}")
async def get_reserve(reserve_id: str, _: Annotated[dict, Depends(staff_user)]) -> dict:
    return await waitlist_service.get_reserve(reserve_id)
