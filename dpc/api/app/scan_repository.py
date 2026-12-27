"""Persist scan lifecycle and read-only fixture ticket data."""

from datetime import timezone

from . import db
from .problems import Problem
from .scan_models import ScanInput


async def mark_failed(scan_id: str, error_code: str) -> None:
    async with db.connection() as conn:
        await conn.execute(
            "UPDATE scans SET state='failed', error_code=%s, finished_at=now() WHERE id=%s AND state IN ('queued','processing')",
            (error_code, scan_id),
        )
        await conn.commit()


async def mark_processing(scan_id: str) -> dict | None:
    async with db.connection() as conn:
        async with conn.transaction():
            cursor = await conn.execute(
                "UPDATE scans SET state='processing', started_at=now() WHERE id=%s AND state='queued' RETURNING *",
                (scan_id,),
            )
            return await cursor.fetchone()


async def fixture_ticket(ticket_code: str) -> dict | None:
    async with db.connection() as conn:
        cursor = await conn.execute(
            "SELECT t.id AS ticket_id, b.screening_id AS performance_id,"
            " (t.status='valid' AND b.status='confirmed') AS valid"
            " FROM tickets t JOIN bookings b ON b.id=t.booking_id WHERE t.code=%s",
            (ticket_code,),
        )
        return await cursor.fetchone()


async def get_scan(scan_id: str) -> dict | None:
    async with db.connection() as conn:
        return await (await conn.execute("SELECT * FROM scans WHERE id=%s", (scan_id,))).fetchone()


async def get_sector(sector_id: str) -> dict | None:
    async with db.connection() as conn:
        return await (await conn.execute(
            "SELECT id,screening_id AS performance_id,capacity,inside FROM sectors WHERE id=%s", (sector_id,)
        )).fetchone()


async def list_sectors() -> list[dict]:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            SELECT s.id, s.screening_id AS performance_id, s.name,
                   s.capacity, s.inside, e.title AS event_title,
                   v.name AS venue_name, p.starts_at
            FROM sectors s
            JOIN screenings p ON p.id=s.screening_id
            JOIN events e ON e.id=p.event_id
            JOIN venues v ON v.id=p.venue_id
            ORDER BY p.starts_at, e.title, s.name, s.id
        """)
        return await cursor.fetchall()


async def list_performances() -> list[dict]:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            SELECT p.id AS performance_id, e.title AS event_title,
                   e.kind AS event_kind, v.name AS venue_name, p.starts_at
            FROM screenings p
            JOIN events e ON e.id=p.event_id
            JOIN venues v ON v.id=p.venue_id
            WHERE p.status='scheduled'
            ORDER BY p.starts_at, e.title, p.id
        """)
        return await cursor.fetchall()


async def create_or_replay(payload: ScanInput, ticket_code: str) -> str | None:
    """Return existing state, or None when a new queued scan was committed."""
    async with db.connection() as conn:
        async with conn.transaction():
            sector = await (await conn.execute("SELECT 1 FROM sectors WHERE id=%s", (payload.sector_id,))).fetchone()
            if sector is None:
                raise Problem(404, "sector-not-found", "Sector not found")
            existing = await (await conn.execute("SELECT * FROM scans WHERE id=%s", (payload.scan_id,))).fetchone()
            if existing:
                same = all(existing[key] == value for key, value in {
                    "ticket_id": payload.ticket_id, "ticket_code": ticket_code,
                    "gate": payload.gate, "sector_id": payload.sector_id,
                    "event_time": payload.event_time.astimezone(timezone.utc),
                }.items())
                if not same:
                    raise Problem(409, "scan-id-conflict", "scan_id already has different content")
                return existing["state"]
            inserted = await (await conn.execute(
                "INSERT INTO scans(id,ticket_id,ticket_code,gate,sector_id,event_time,state) "
                "VALUES (%s,%s,%s,%s,%s,%s,'queued') ON CONFLICT (id) DO NOTHING RETURNING id",
                (payload.scan_id, payload.ticket_id, ticket_code, payload.gate,
                 payload.sector_id, payload.event_time),
            )).fetchone()
            if inserted is None:
                raise Problem(409, "scan-id-conflict", "Concurrent scan_id submission; retry identical request")
            return None
