"""Read the DPC waitlist projection for the UI."""

from . import db


async def list_entries() -> list[dict]:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            SELECT w.id AS waitlist_id, w.performance_id, e.title AS event_title,
                   p.starts_at, w.buyer_id, u.display_name AS buyer_name,
                   w.status, w.created_at, a.web_reserve_id
            FROM waitlist_entries w
            JOIN screenings p ON p.id=w.performance_id
            JOIN events e ON e.id=p.event_id
            JOIN users u ON u.id=w.buyer_id
            LEFT JOIN waitlist_assignments a ON a.waitlist_id=w.id
            ORDER BY CASE w.status WHEN 'waiting' THEN 0 ELSE 1 END,
                     w.created_at, w.id
        """)
        return await cursor.fetchall()


async def list_buyers() -> list[dict]:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            SELECT id AS buyer_id, display_name AS buyer_name, role AS buyer_role
            FROM users
            ORDER BY display_name, id
        """)
        return await cursor.fetchall()
