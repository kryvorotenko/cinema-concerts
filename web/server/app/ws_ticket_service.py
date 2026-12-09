"""One-use WebSocket ticket lifecycle."""

import hashlib
import secrets
from datetime import datetime

from . import config, ws_ticket_repository
from .problems import Problem


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue(session_token: str) -> tuple[str, datetime]:
    ticket = secrets.token_urlsafe(32)
    expires_at = await ws_ticket_repository.issue(
        _digest(ticket), _digest(session_token), config.WS_TICKET_TTL_SECONDS
    )
    if expires_at is None:
        raise Problem(401, "unauthenticated", "Authentication required")
    return ticket, expires_at


async def consume(ticket: str) -> dict | None:
    return await ws_ticket_repository.consume(_digest(ticket))
