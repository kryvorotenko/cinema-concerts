import asyncio
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Self

import psycopg
from psycopg import AsyncConnection
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import config, db, idempotency
from . import seats as seatmap
from .faults import fault, pause
from .formats import decode_cursor, encode_cursor, iso, money
from .jsonlog import log
from .problems import Problem


OPERATION = "POST /v1/holds"


@dataclass
class HoldResult:
    status_code: int
    body: dict[str, Any]
    headers: dict[str, str]


class HoldPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    holder_name: str = Field(min_length=1, max_length=100)

    @field_validator("holder_name")
    @classmethod
    def printable_name(cls, value: str) -> str:
        if any(unicodedata.category(char) in ("Cc", "Cs") for char in value):
            raise ValueError("holder_name must not contain control characters")
        return value


class HoldCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    category_id: str = Field(min_length=1, max_length=64)
    seats: int | None = Field(default=None, ge=1, le=config.HOLD_MAX_SEATS)
    seat_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(
        default=None, min_length=1, max_length=config.HOLD_MAX_SEATS
    )

    @field_validator("category_id")
    @classmethod
    def plain_category_id(cls, value: str) -> str:
        if any(unicodedata.category(char) in ("Cc", "Cs") for char in value):
            raise ValueError("category_id must not contain control characters")
        return value

    @field_validator("seat_ids")
    @classmethod
    def plain_seat_ids(cls, values: list[str] | None) -> list[str] | None:
        if values is not None and any(unicodedata.category(char) in ("Cc", "Cs") for value in values for char in value):
            raise ValueError("seat_ids must not contain control characters")
        return values

    @model_validator(mode="before")
    @classmethod
    def reject_null_and_multiple_selection_fields(cls, value: Any) -> Any:
        if isinstance(value, dict):
            supplied = [name for name in ("seats", "seat_ids") if name in value]
            if len(supplied) != 1 or value[supplied[0]] is None:
                raise ValueError("send exactly one non-null selection field")
        return value

    @model_validator(mode="after")
    def exactly_one_way(self) -> Self:
        if (self.seats is None) == (self.seat_ids is None):
            raise ValueError("send either seats or seat_ids")
        if self.seat_ids is not None and len(set(self.seat_ids)) != len(self.seat_ids):
            raise ValueError("seat_ids must be unique")
        return self

    @property
    def count(self) -> int:
        return len(self.seat_ids) if self.seat_ids is not None else int(self.seats or 0)


_HOLD_SELECT = """
    SELECT b.id, b.screening_id, b.category_id, b.seats, b.holder_name, b.status, b.version,
           b.created_at, b.hold_expires_at, c.price_minor, c.currency,
           t.id AS ticket_id, t.code AS ticket_code, t.status AS ticket_status
    FROM bookings b JOIN seat_categories c ON c.id = b.category_id
    LEFT JOIN tickets t ON t.booking_id = b.id
"""


def _view(row: dict[str, Any], places: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    view = {
        "id": row["id"],
        "performance_id": row["screening_id"],
        "category_id": row["category_id"],
        "seats": row["seats"],
        "holder_name": row["holder_name"],
        "status": row["status"],
        "version": row["version"],
        "created_at": iso(row["created_at"]),
        "expires_at": iso(row["hold_expires_at"]),
        "total": money(row["seats"] * row["price_minor"], row["currency"]),
        "ticket": {
            "id": row["ticket_id"],
            "code": row["ticket_code"],
            "status": row["ticket_status"],
        } if row["ticket_id"] is not None else None,
    }
    if places is not None:
        view["places"] = places
    return view


async def _views(conn: AsyncConnection, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not await seatmap.explicit_seats_enabled(conn):
        return [_view(r) for r in rows]
    placed = await seatmap.places_of(conn, [r["id"] for r in rows])
    return [_view(r, placed.get(r["id"], [])) for r in rows]


async def _take_seats_unprotected(conn: AsyncConnection, category_id: str, seats: int) -> bool:
    cur = await conn.execute(
        """
        SELECT c.available, c.sales_open
        FROM seat_categories c JOIN screenings s ON s.id = c.screening_id
        WHERE c.id = %s AND s.status = 'scheduled' AND s.starts_at > now()
        """,
        (category_id,),
    )
    row = await cur.fetchone()
    if row is None or not row["sales_open"] or row["available"] < seats:
        return False
    await asyncio.sleep(0)
    await conn.execute(
        "UPDATE seat_categories SET available = %s WHERE id = %s", (row["available"] - seats, category_id)
    )
    return True


async def _take_seats(conn: AsyncConnection, category_id: str, seats: int) -> bool:
    if config.INVARIANT_MODE == "unprotected":
        return await _take_seats_unprotected(conn, category_id, seats)
    cur = await conn.execute(
        """
        UPDATE seat_categories c SET available = c.available - %(seats)s
        FROM screenings s
        WHERE c.id = %(category)s AND s.id = c.screening_id
          AND c.sales_open AND c.available >= %(seats)s
          AND s.status = 'scheduled' AND s.starts_at > now()
        RETURNING c.id
        """,
        {"seats": seats, "category": category_id},
    )
    return await cur.fetchone() is not None


async def expire_due(conn: AsyncConnection, category_id: str) -> int:
    cur = await conn.execute(
        """
        WITH due AS (
            SELECT id FROM bookings
            WHERE category_id = %s AND status = 'held' AND hold_expires_at <= now()
            ORDER BY id FOR UPDATE
        )
        UPDATE bookings b SET status = 'expired', version = b.version + 1
        FROM due WHERE b.id = due.id
        RETURNING b.seats
        """,
        (category_id,),
    )
    freed = sum(row["seats"] for row in await cur.fetchall())
    if freed:
        await conn.execute("UPDATE seat_categories SET available = available + %s WHERE id = %s", (freed, category_id))
    return freed


async def _why_not(conn: AsyncConnection, category_id: str, seats: int) -> Problem:
    cur = await conn.execute(
        """
        SELECT c.sales_open, c.available, s.status, s.starts_at > now() AS upcoming
        FROM seat_categories c JOIN screenings s ON s.id = c.screening_id WHERE c.id = %s
        """,
        (category_id,),
    )
    row = await cur.fetchone()
    if row is None:
        return Problem(404, "not-found", "Category not found")
    if row["status"] != "scheduled" or not row["upcoming"]:
        return Problem(
            409, "performance-unavailable", "Performance is not on sale", "It is cancelled, finished or started"
        )
    if not row["sales_open"]:
        return Problem(409, "sales-closed", "Sales of this category are closed")
    return Problem(409, "not-enough-seats", "Not enough free seats", f"Requested {seats}, available {row['available']}")


async def _create(conn: AsyncConnection, user: dict[str, Any], body: HoldCreate) -> dict[str, Any]:
    if body.seat_ids is not None and not await seatmap.explicit_seats_enabled(conn):
        raise Problem(422, "seat-selection-disabled", "Seat selection is not enabled")
    count = body.count
    taken = await _take_seats(conn, body.category_id, count)
    if not taken and await expire_due(conn, body.category_id):
        taken = await _take_seats(conn, body.category_id, count)
    if not taken:
        raise await _why_not(conn, body.category_id, count)

    hold_id = str(uuid.uuid4())
    await conn.execute(
        """
        INSERT INTO bookings (id, user_id, screening_id, category_id, seats, holder_name, hold_expires_at)
        SELECT %s, %s, c.screening_id, c.id, %s, %s, now() + make_interval(mins => %s)
        FROM seat_categories c WHERE c.id = %s
        """,
        (hold_id, user["id"], count, user["display_name"], config.HOLD_MINUTES, body.category_id),
    )
    if body.seat_ids is not None:
        await seatmap.assign_chosen(conn, hold_id, body.category_id, body.seat_ids)
    elif not await seatmap.assign_automatically(conn, hold_id, body.category_id, count):
        log("seats.unassigned", hold_id=hold_id, category_id=body.category_id, seats=count)
    await pause("slow_request")
    cur = await conn.execute(_HOLD_SELECT + " WHERE b.id = %s", (hold_id,))
    return (await _views(conn, [await cur.fetchone()]))[0]


async def create_hold(
    body: HoldCreate,
    user: dict[str, Any],
    key: str,
) -> HoldResult:
    digest = idempotency.fingerprint(body.model_dump(exclude_none=True))
    async with db.connection() as conn, conn.transaction():
        replay = await idempotency.begin(conn, user["id"], key, OPERATION, digest)
        if replay is not None:
            headers = {"Idempotent-Replayed": "true"}
            if replay.location:
                headers["Location"] = replay.location
            if replay.etag:
                headers["ETag"] = replay.etag
            return HoldResult(replay.status_code, replay.body, headers)
        hold = await _create(conn, user, body)
        headers = {"Location": f"/v1/holds/{hold['id']}", "ETag": f'"{hold["version"]}"'}
        await idempotency.complete(conn, user["id"], key, OPERATION, digest, 201, hold, headers)

    fault("after_commit_before_response")
    return HoldResult(201, hold, headers)


async def list_holds(
    user: dict[str, Any],
    limit: int = 20,
    cursor: str | None = None,
) -> dict[str, Any]:
    after_time, after_id = decode_cursor(cursor) if cursor else (None, None)
    async with db.connection() as conn:
        cur = await conn.execute(
            _HOLD_SELECT
            + """
            WHERE b.user_id = %(user)s
              AND (%(after_time)s::timestamptz IS NULL OR (b.created_at, b.id) < (%(after_time)s, %(after_id)s))
            ORDER BY b.created_at DESC, b.id DESC
            LIMIT %(limit)s
            """,
            {"user": user["id"], "after_time": after_time, "after_id": after_id, "limit": limit + 1},
        )
        rows = await cur.fetchall()
        page = rows[:limit]
        items = await _views(conn, page)
    more = len(rows) > limit
    return {
        "items": items,
        "next_cursor": encode_cursor(page[-1]["created_at"], page[-1]["id"]) if more else None,
    }


async def update_hold(
    hold_id: str, body: HoldPatch, user: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    async with db.connection() as conn, conn.transaction():
        cur = await conn.execute(
            """
            UPDATE bookings SET holder_name = %s, version = version + 1
            WHERE id = %s AND user_id = %s AND status IN ('held', 'confirmed')
            RETURNING id
            """,
            (body.holder_name, hold_id, user["id"]),
        )
        if await cur.fetchone() is None:
            cur = await conn.execute(
                "SELECT status FROM bookings WHERE id = %s AND user_id = %s", (hold_id, user["id"])
            )
            current = await cur.fetchone()
            if current is None:
                raise Problem(404, "not-found", "Hold not found")
            raise Problem(
                409, "hold-not-editable", "Hold can no longer be changed", f"Its status is {current['status']}"
            )
        cur = await conn.execute(_HOLD_SELECT + " WHERE b.id = %s", (hold_id,))
        row = await cur.fetchone()
        view = (await _views(conn, [row]))[0]
    return view, row["version"]


async def get_hold(
    hold_id: str, user: dict[str, Any]
) -> tuple[dict[str, Any], int]:
    async with db.connection() as conn:
        cur = await conn.execute(_HOLD_SELECT + " WHERE b.id = %s AND b.user_id = %s", (hold_id, user["id"]))
        row = await cur.fetchone()
        view = (await _views(conn, [row]))[0] if row else None
    if row is None:
        raise Problem(404, "not-found", "Hold not found")
    return view, row["version"]


async def sweep_forever() -> None:
    while True:
        await asyncio.sleep(config.HOLD_SWEEP_S)
        try:
            freed = 0
            async with db.connection() as conn:
                cur = await conn.execute(
                    """
                    SELECT DISTINCT category_id FROM bookings
                    WHERE status = 'held' AND hold_expires_at <= now() ORDER BY category_id LIMIT 50
                    """
                )
                categories = [r["category_id"] for r in await cur.fetchall()]
                for category_id in categories:
                    async with conn.transaction():
                        freed += await expire_due(conn, category_id)
            if freed:
                log("holds.expired", seats=freed, categories=len(categories))
        except (psycopg.Error, OSError) as exc:
            log("holds.sweep_failed", error=type(exc).__name__)
