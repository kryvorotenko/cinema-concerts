from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from . import db
from .auth import current_user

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


async def head(user_id: str) -> int:
    async with db.connection() as conn:
        cursor = await conn.execute(
            "SELECT COALESCE(max(sequence_id), 0) AS position FROM notifications WHERE user_id = %s",
            (user_id,),
        )
        return (await cursor.fetchone())["position"]


async def page(user_id: str, after: int, through: int, limit: int = PAGE_SIZE) -> list[Notification]:
    async with db.connection() as conn:
        cursor = await conn.execute(
            """
            SELECT sequence_id AS position, type AS kind, payload, created_at
            FROM notifications
            WHERE user_id = %s AND sequence_id > %s AND sequence_id <= %s
            ORDER BY sequence_id
            LIMIT %s
            """,
            (user_id, after, through, limit),
        )
        return [Notification.model_validate(row) for row in await cursor.fetchall()]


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
