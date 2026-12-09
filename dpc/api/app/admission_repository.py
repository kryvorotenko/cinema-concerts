"""Atomic ticket effect and sector occupancy persistence."""

import asyncio
from datetime import timezone

from psycopg.types.json import Jsonb

from . import config, db
from .scan_models import TicketResult


async def apply_decision(row: dict, ticket: TicketResult) -> dict:
    async with db.connection() as conn:
        async with conn.transaction():
            # The ticket effect key is stable across distinct scan IDs.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (row["ticket_id"],))
            previous = await (await conn.execute(
                "SELECT decision FROM processed_effects WHERE handler='admission' AND effect_key=%s",
                (row["ticket_id"],),
            )).fetchone()
            if previous:
                decision = previous["decision"]
            else:
                unsafe = config.RESOURCE_MODE == "unprotected"
                if unsafe and not row["sector_id"].startswith("dpc-test-"):
                    raise RuntimeError("unsafe mode is limited to dpc-test- sectors")
                query = "SELECT id,screening_id,capacity,inside FROM sectors WHERE id=%s"
                if not unsafe:
                    query += " FOR UPDATE"
                sector = await (await conn.execute(query, (row["sector_id"],))).fetchone()
                if not sector:
                    raise RuntimeError("sector disappeared")
                accepted = (ticket.valid and ticket.ticket_id == row["ticket_id"]
                            and ticket.performance_id == sector["screening_id"]
                            and sector["inside"] < sector["capacity"])
                reason = "accepted" if accepted else (
                    "invalid_ticket" if not ticket.valid or ticket.ticket_id != row["ticket_id"] else
                    "wrong_performance" if ticket.performance_id != sector["screening_id"] else "sector_full"
                )
                if unsafe:
                    await asyncio.sleep(0.08)  # explicit race demonstration on isolated fixtures
                if accepted:
                    if unsafe:
                        await conn.execute("UPDATE sectors SET inside=%s WHERE id=%s", (sector["inside"] + 1, sector["id"]))
                    else:
                        await conn.execute("UPDATE sectors SET inside=inside+1 WHERE id=%s", (sector["id"],))
                decision = {"accepted": accepted, "reason": reason, "performance_id": sector["screening_id"], "sector_id": sector["id"]}
                await conn.execute(
                    "INSERT INTO processed_effects(handler,effect_key,event_id,decision) VALUES ('admission',%s,%s,%s)",
                    (row["ticket_id"], row["id"], Jsonb(decision)),
                )
                telemetry_event = {
                    "event_id": f"admission:{row['id']}",
                    "scan_id": row["id"],
                    "performance_id": sector["screening_id"],
                    "ticket_id": row["ticket_id"],
                    "gate": row["gate"],
                    "sector_id": sector["id"],
                    "accepted": accepted,
                    "kind": "scan",
                    "event_time": row["event_time"].astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                }
                await conn.execute(
                    """INSERT INTO outbox(id,topic,event_type,aggregate_id,aggregate_version,payload)
                       VALUES (%s,%s,'admission.decided',%s,1,%s)""",
                    (telemetry_event["event_id"], config.TOPIC_TICKET_TELEMETRY,
                     row["gate"], Jsonb(telemetry_event)),
                )
            await conn.execute(
                "UPDATE scans SET state=%s, decision=%s, finished_at=now(), receiver_calls=receiver_calls+1 WHERE id=%s",
                ("done" if decision["accepted"] else "rejected", Jsonb(decision), row["id"]),
            )
            return decision
