"""Persist and atomically consume single-use WebSocket tickets."""

from datetime import datetime

from . import db


async def issue(ticket_hash: str, session_hash: str, ttl_seconds: int) -> datetime | None:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            INSERT INTO ws_tickets (ticket_hash, session_hash, expires_at)
            SELECT %s, token_hash, LEAST(expires_at, clock_timestamp() + make_interval(secs => %s))
            FROM sessions
            WHERE token_hash = %s AND expires_at > clock_timestamp()
            FOR KEY SHARE
            RETURNING expires_at
        """, (ticket_hash, ttl_seconds, session_hash))
        row = await cursor.fetchone()
        return row["expires_at"] if row else None


async def consume(ticket_hash: str) -> dict | None:
    async with db.connection() as conn:
        cursor = await conn.execute("""
            DELETE FROM ws_tickets t USING sessions s
            WHERE t.ticket_hash = %s AND t.expires_at > clock_timestamp()
              AND s.token_hash = t.session_hash AND s.expires_at > clock_timestamp()
            RETURNING s.token_hash AS session_hash, s.user_id
        """, (ticket_hash,))
        return await cursor.fetchone()
