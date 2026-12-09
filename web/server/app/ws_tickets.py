from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from . import ws_ticket_service
from .auth import session_token

router = APIRouter(tags=["notifications"])


class Ticket(BaseModel):
    ticket: str
    expires_at: datetime


@router.post("/v1/ws-tickets", status_code=201)
async def issue_ticket(token: Annotated[str, Depends(session_token)], response: Response) -> Ticket:
    ticket, expires_at = await ws_ticket_service.issue(token)
    response.headers["Cache-Control"] = "no-store"
    return Ticket(ticket=ticket, expires_at=expires_at)


async def consume(ticket: str) -> dict | None:
    return await ws_ticket_service.consume(ticket)
