import asyncio
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

import psycopg

from . import config, db
from .auth import current_user
from .jsonlog import log
from .problems import Problem

router = APIRouter(prefix="/v1/me/notifications", tags=["notifications"])
User = Annotated[dict[str, Any], Depends(current_user)]
Position = Annotated[int, Query(ge=0, le=2**63 - 1)]
PAGE_SIZE = 50


class Notification(BaseModel):
    position: int
    kind: str
    payload: dict[str, Any]
    created_at: datetime


class Feed(BaseModel):
    items: list[Notification]


class Head(BaseModel):
    position: int


class Snapshot(Feed, Head):
    pass


async def head(user_id: str) -> int:
    async with db.connection() as conn:
        cursor = await conn.execute(
            """
            SELECT greatest(COALESCE((SELECT max(sequence_id) FROM notifications WHERE user_id = %s), 0),
                            COALESCE((SELECT position FROM web_notification_floor WHERE user_id = %s), 0)) AS position
            """, (user_id, user_id),
        )
        return (await cursor.fetchone())["position"]


async def page(user_id: str, after: int, through: int, limit: int = PAGE_SIZE) -> list[Notification]:
    async with db.connection() as conn:
        cursor = await conn.execute(
            """
            SELECT COALESCE(floor.position, 0) AS floor, item.* FROM (SELECT %s::text AS user_id) AS owner
            LEFT JOIN web_notification_floor floor USING (user_id)
            LEFT JOIN LATERAL (
                SELECT sequence_id AS position, type AS kind, payload, created_at FROM notifications
                WHERE user_id = owner.user_id AND sequence_id > %s AND sequence_id <= %s
                ORDER BY sequence_id LIMIT %s
            ) item ON true ORDER BY item.position
            """,
            (user_id, after, through, limit),
        )
        rows = await cursor.fetchall()
        if after < rows[0]["floor"]:
            raise Problem(410, "notification-cursor-expired", "Notification cursor expired",
                          "Reload /v1/me/notifications/snapshot before resuming",
                          headers={"Cache-Control": "no-store"})
        return [Notification.model_validate(row) for row in rows if row["position"] is not None]


async def snapshot(user_id: str) -> Snapshot:
    async with db.connection() as conn, conn.transaction():
        await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor = await conn.execute(
            """SELECT sequence_id AS position, type AS kind, payload, created_at FROM notifications
               WHERE user_id = %s ORDER BY sequence_id DESC LIMIT 100""", (user_id,),
        )
        rows = await cursor.fetchall()
        if rows:
            return Snapshot(position=rows[0]["position"], items=[Notification.model_validate(row) for row in reversed(rows)])
        cursor = await conn.execute("SELECT position FROM web_notification_floor WHERE user_id = %s", (user_id,))
        floor = await cursor.fetchone()
        return Snapshot(position=floor["position"] if floor else 0, items=[])


async def prune() -> None:
    async with db.connection() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(83421, 5)")
        await conn.execute(
            """
            WITH cutoff AS (SELECT now() - %s * interval '1 second' AS time),
            candidates AS (
                SELECT user_id, max(sequence_id) FILTER (WHERE created_at < cutoff.time) AS last_expired,
                       min(sequence_id) FILTER (WHERE created_at >= cutoff.time) AS first_kept
                FROM notifications CROSS JOIN cutoff GROUP BY user_id
            ), removed AS (
                DELETE FROM notifications n USING candidates c WHERE n.user_id = c.user_id
                AND n.sequence_id <= c.last_expired AND (c.first_kept IS NULL OR n.sequence_id < c.first_kept)
                RETURNING n.user_id, n.sequence_id
            )
            INSERT INTO web_notification_floor (user_id, position)
            SELECT user_id, max(sequence_id) FROM removed GROUP BY user_id
            ON CONFLICT (user_id) DO UPDATE SET position = greatest(web_notification_floor.position, excluded.position)
            """, (config.NOTIFICATION_RETENTION_SECONDS,),
        )
        await conn.execute("DELETE FROM web_gateway_connections WHERE expires_at <= clock_timestamp()")


async def prune_forever() -> None:
    while True:
        await asyncio.sleep(config.NOTIFICATION_CLEANUP_SECONDS)
        try:
            await prune()
        except (psycopg.Error, OSError) as exc:
            log("notifications.cleanup_error", error=type(exc).__name__)


@router.get("")
async def list_notifications(
    user: User,
    response: Response,
    after: Position = 0,
    through: Position = 2**63 - 1,
    limit: Annotated[int, Query(ge=1, le=PAGE_SIZE)] = PAGE_SIZE,
) -> Feed:
    response.headers["Cache-Control"] = "no-store"
    return Feed(items=await page(user["id"], after, through, limit))


@router.get("/head")
async def notifications_head(user: User, response: Response) -> Head:
    response.headers["Cache-Control"] = "no-store"
    return Head(position=await head(user["id"]))


@router.get("/snapshot")
async def notifications_snapshot(user: User, response: Response) -> Snapshot:
    response.headers["Cache-Control"] = "no-store"
    return await snapshot(user["id"])
