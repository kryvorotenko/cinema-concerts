"""Web-owned returned seat reserve and one-time ticket issuance after DPC assignment."""

from typing import Annotated, Any
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends

from . import config, db
from .auth import staff_user
from .problems import Problem

router = APIRouter(tags=["waitlist"], dependencies=[Depends(staff_user)])


async def _dpc(method: str, path: str, payload: dict | None = None) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            return await client.request(
                method, f"{config.DPC_API_URL.rstrip('/')}{path}", json=payload,
                headers={"Authorization": f"Bearer {config.WEB_RESERVE_TOKEN}"},
            )
    except httpx.RequestError as exc:
        raise Problem(503, "dpc-unavailable", "Waitlist service unavailable", headers={"Retry-After": "2"}) from exc


async def _issued(conn, reserve: dict) -> dict:
    ticket = await (await conn.execute(
        "SELECT id FROM tickets WHERE booking_id=%s", (reserve["target_booking_id"],)
    )).fetchone()
    if ticket is None:
        raise Problem(500, "issued-ticket-missing", "Issued waitlist ticket is missing")
    return {"web_reserve_id": reserve["id"], "assignment_id": reserve["assignment_id"],
            "booking_id": reserve["target_booking_id"], "ticket_id": ticket["id"], "status": "issued"}


@router.post("/v1/staff/tickets/{ticket_id}/return", status_code=202)
async def return_ticket(ticket_id: str, _: Annotated[dict, Depends(staff_user)]) -> dict:
    """Refund one physical seat and keep it outside free sale for DPC waitlist."""
    async with db.connection() as conn:
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"web-return:{ticket_id}",))
            reserve = await (await conn.execute(
                "SELECT * FROM web_returned_seat_reserves WHERE source_ticket_id=%s FOR UPDATE", (ticket_id,)
            )).fetchone()
            if reserve is None:
                source = await (await conn.execute(
                    """SELECT t.id AS ticket_id,t.status AS ticket_status,b.id AS booking_id,
                              b.status AS booking_status,b.seats,b.screening_id,b.category_id,
                              bs.seat_id
                       FROM tickets t JOIN bookings b ON b.id=t.booking_id
                       LEFT JOIN booking_seats bs ON bs.booking_id=b.id
                       WHERE t.id=%s FOR UPDATE OF t,b""",
                    (ticket_id,),
                )).fetchone()
                if source is None:
                    raise Problem(404, "ticket-not-found", "Ticket not found")
                if source["ticket_status"] != "valid" or source["booking_status"] != "confirmed":
                    raise Problem(409, "ticket-not-returnable", "Ticket is not confirmed and valid")
                if source["seats"] != 1 or source["seat_id"] is None:
                    raise Problem(409, "physical-seat-required", "Return requires one assigned physical seat")
                reserve_id = f"return:{uuid4()}"
                await conn.execute("UPDATE bookings SET status='refunded',version=version+1 WHERE id=%s", (source["booking_id"],))
                await conn.execute("UPDATE tickets SET status='refunded' WHERE id=%s", (ticket_id,))
                await conn.execute(
                    """INSERT INTO web_returned_seat_reserves
                       (id,source_ticket_id,source_booking_id,performance_id,category_id,seat_id)
                       VALUES (%s,%s,%s,%s,%s,%s)""",
                    (reserve_id,ticket_id,source["booking_id"],source["screening_id"],
                     source["category_id"],source["seat_id"]),
                )
                reserve = {"id": reserve_id, "performance_id": source["screening_id"],
                           "seat_id": source["seat_id"], "status": "reserved"}

    reply = await _dpc("POST", "/internal/waitlist/reserves", {
        "web_reserve_id": reserve["id"], "performance_id": reserve["performance_id"], "seat_id": reserve["seat_id"],
    })
    if reply.status_code not in (200, 201):
        raise Problem(503, "reserve-not-synchronized", "Web reserve is saved; retry DPC synchronization",
                      headers={"Retry-After": "2"})
    async with db.connection() as conn:
        await conn.execute("UPDATE web_returned_seat_reserves SET dpc_notified_at=now() WHERE id=%s", (reserve["id"],))
    return {"web_reserve_id": reserve["id"], "status": reserve["status"], "dpc_status": reply.json()["status"]}


@router.post("/v1/staff/waitlist/reserves/{reserve_id}/fulfill")
async def fulfill(reserve_id: str, _: Annotated[dict, Depends(staff_user)]) -> dict:
    async with db.connection() as conn:
        reserve = await (await conn.execute(
            "SELECT * FROM web_returned_seat_reserves WHERE id=%s", (reserve_id,)
        )).fetchone()
        if reserve is None:
            raise Problem(404, "reserve-not-found", "Returned seat reserve not found")
        if reserve["status"] == "issued":
            return await _issued(conn, reserve)

    reply = await _dpc("GET", f"/internal/waitlist/assignments/{reserve_id}")
    if reply.status_code == 404:
        raise Problem(409, "assignment-not-ready", "Waitlist assignment is not ready", headers={"Retry-After": "2"})
    if reply.status_code != 200:
        raise Problem(503, "assignment-unavailable", "Waitlist assignment unavailable", headers={"Retry-After": "2"})
    assignment = reply.json()
    if (assignment.get("web_reserve_id") != reserve_id or
            assignment.get("performance_id") != reserve["performance_id"] or
            assignment.get("seat_id") != reserve["seat_id"]):
        raise Problem(409, "assignment-mismatch", "Assignment does not match the Web reserve")

    async with db.connection() as conn:
        async with conn.transaction():
            reserve = await (await conn.execute(
                "SELECT * FROM web_returned_seat_reserves WHERE id=%s FOR UPDATE", (reserve_id,)
            )).fetchone()
            if reserve["status"] == "issued":
                return await _issued(conn, reserve)
            buyer = await (await conn.execute(
                "SELECT id,display_name FROM users WHERE id=%s", (assignment["buyer_id"],)
            )).fetchone()
            if buyer is None:
                raise Problem(409, "buyer-missing", "Assigned buyer does not exist in Web")
            occupied = await (await conn.execute(
                "SELECT 1 FROM booking_seats WHERE seat_id=%s", (reserve["seat_id"],)
            )).fetchone()
            if occupied:
                raise Problem(409, "reserved-seat-taken", "Returned seat is already booked")
            booking_id, ticket_id = str(uuid4()), str(uuid4())
            await conn.execute(
                """INSERT INTO bookings(id,user_id,screening_id,category_id,seats,holder_name,status,hold_expires_at)
                   VALUES (%s,%s,%s,%s,1,%s,'confirmed',now()+interval '1 day')""",
                (booking_id,buyer["id"],reserve["performance_id"],reserve["category_id"],buyer["display_name"]),
            )
            await conn.execute("INSERT INTO booking_seats(seat_id,booking_id) VALUES (%s,%s)", (reserve["seat_id"],booking_id))
            await conn.execute("INSERT INTO tickets(id,booking_id,code) VALUES (%s,%s,%s)",
                               (ticket_id,booking_id,f"WL-{uuid4().hex}"))
            await conn.execute(
                """UPDATE web_returned_seat_reserves
                   SET status='issued',assignment_id=%s,target_booking_id=%s,issued_at=now()
                   WHERE id=%s""",
                (assignment["assignment_id"],booking_id,reserve_id),
            )
    return {"web_reserve_id": reserve_id, "assignment_id": assignment["assignment_id"],
            "booking_id": booking_id, "ticket_id": ticket_id, "status": "issued"}


@router.get("/v1/staff/waitlist/reserves/{reserve_id}")
async def get_reserve(reserve_id: str, _: Annotated[dict, Depends(staff_user)]) -> dict:
    async with db.connection() as conn:
        reserve = await (await conn.execute(
            "SELECT * FROM web_returned_seat_reserves WHERE id=%s", (reserve_id,)
        )).fetchone()
        if reserve is None:
            raise Problem(404, "reserve-not-found", "Returned seat reserve not found")
        if reserve["status"] == "issued":
            return await _issued(conn, reserve)
        return {"web_reserve_id": reserve_id, "status": reserve["status"],
                "seat_id": reserve["seat_id"], "dpc_notified": reserve["dpc_notified_at"] is not None}
