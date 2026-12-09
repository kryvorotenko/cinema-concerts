"""Read ticket and booking state without changing Web ownership."""

from typing import Any

from . import db


async def find_by_code_or_id(code: str) -> dict[str, Any] | None:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            SELECT t.id, t.status AS ticket_status, b.screening_id, b.status AS booking_status
            FROM tickets t JOIN bookings b ON b.id = t.booking_id
            WHERE t.code = %(value)s OR t.id = %(value)s
            ORDER BY (t.code = %(value)s) DESC
            LIMIT 1
        """, {"value": code})
        return await cursor.fetchone()
