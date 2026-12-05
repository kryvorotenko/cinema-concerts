import hashlib
import secrets
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from . import config, db
from .auth import session_token
from .problems import Problem

router = APIRouter(tags=["notifications"])


class Ticket(BaseModel):
    ticket: str
    expires_at: datetime


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/v1/ws-tickets", status_code=201)
async def issue_ticket(token: Annotated[str, Depends(session_token)], response: Response) -> Ticket:
    ticket = secrets.token_urlsafe(32)
    async with db.connection() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO ws_tickets (ticket_hash, session_hash, expires_at)
            SELECT %s, token_hash, LEAST(expires_at, clock_timestamp() + make_interval(secs => %s))
            FROM sessions
            WHERE token_hash = %s AND expires_at > clock_timestamp()
            FOR KEY SHARE
            RETURNING expires_at
            """,
            (digest(ticket), config.WS_TICKET_TTL_SECONDS, digest(token)),
        )
        row = await cursor.fetchone()
    if row is None:
        raise Problem(401, "unauthenticated", "Authentication required")
    response.headers["Cache-Control"] = "no-store"
    return Ticket(ticket=ticket, expires_at=row["expires_at"])


async def consume(ticket: str) -> dict | None:
    async with db.connection() as conn:
        cursor = await conn.execute(
            """
            DELETE FROM ws_tickets t USING sessions s
            WHERE t.ticket_hash = %s AND t.expires_at > clock_timestamp()
              AND s.token_hash = t.session_hash AND s.expires_at > clock_timestamp()
            RETURNING s.token_hash AS session_hash, s.user_id
            """,
            (digest(ticket),),
        )
        return await cursor.fetchone()
