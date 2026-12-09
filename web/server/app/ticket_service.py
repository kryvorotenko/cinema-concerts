"""Read-only ticket verification offered to DPC."""

from typing import Any

from . import ticket_repository
from .problems import Problem


async def get_ticket(code: str) -> dict[str, Any]:
    row = await ticket_repository.find_by_code_or_id(code)
    if row is None:
        raise Problem(404, "not-found", "Ticket not found")
    return {
        "ticket_id": row["id"],
        "performance_id": row["screening_id"],
        "valid": row["ticket_status"] == "valid" and row["booking_status"] == "confirmed",
    }
