from typing import Any

from fastapi import APIRouter, Depends

from . import ticket_service
from .auth import service_caller

router = APIRouter(tags=["tickets"], dependencies=[Depends(service_caller)])


@router.get("/v1/tickets/{code}")
async def get_ticket(code: str) -> dict[str, Any]:
    return await ticket_service.get_ticket(code)
