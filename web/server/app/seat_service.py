"""Feature and seat-list use cases for the Web API."""

from typing import Any

from . import db, seat_repository
from .problems import Problem


async def features() -> dict[str, bool]:
    async with db.connection() as conn:
        return {"explicit_seats": await seat_repository.explicit_seats_enabled(conn)}


async def list_seats(category_id: str) -> dict[str, Any]:
    async with db.connection() as conn:
        if not await seat_repository.explicit_seats_enabled(conn):
            raise Problem(404, "feature-disabled", "Seat selection is not enabled")
        if not await seat_repository.category_exists(conn, category_id):
            raise Problem(404, "not-found", "Category not found")
        rows = await seat_repository.list_category_seats(conn, category_id)
    return {"items": [
        {"id": row["id"], "row": row["row_label"], "number": row["seat_number"], "free": row["free"]}
        for row in rows
    ]}
