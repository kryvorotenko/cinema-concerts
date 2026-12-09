"""SQL access for the event catalog and category sales state."""

from typing import Any

from . import db


async def list_events() -> list[dict[str, Any]]:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            SELECT s.id, s.event_id, e.title, e.kind, s.starts_at, s.duration_min, s.status,
                   v.id AS venue_id, v.name AS venue_name, v.city, v.time_zone
            FROM screenings s
            JOIN events e ON e.id = s.event_id
            JOIN venues v ON v.id = s.venue_id
            ORDER BY s.starts_at, s.id
            LIMIT 100
        """)
        return await cursor.fetchall()


async def list_categories(performance_id: str) -> tuple[bool, list[dict[str, Any]]]:
    async with db.connection() as conn:
        cursor = await conn.execute("SELECT 1 FROM screenings WHERE id = %s", (performance_id,))
        if await cursor.fetchone() is None:
            return False, []
        cursor = await conn.execute("""
            SELECT id, screening_id, name, capacity, available, price_minor, currency, sales_open
            FROM seat_categories WHERE screening_id = %s ORDER BY price_minor DESC, id
        """, (performance_id,))
        return True, await cursor.fetchall()


async def set_sales(category_id: str, open_: bool) -> dict[str, Any] | None:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            UPDATE seat_categories SET sales_open = %s WHERE id = %s
            RETURNING id, screening_id, name, capacity, available, price_minor, currency, sales_open
        """, (open_, category_id))
        return await cursor.fetchone()
