import argparse
import asyncio
import json
from contextlib import asynccontextmanager
from hashlib import sha256

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import broker, config
from .jsonlog import log


class TransientDeliveryError(RuntimeError):
    """The external provider may recover; keep the durable delivery pending."""


@asynccontextmanager
async def locked_delivery(delivery_id):
    async with await psycopg.AsyncConnection.connect(config.DATABASE_URL, autocommit=True, row_factory=dict_row) as conn:
        await conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 414))", (delivery_id,))
        yield conn


async def process(record, handler, handle):
    try:
        event = json.loads(record.value)
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError("invalid event envelope")
        if event["type"] != "payment.requested":
            return
        delivery_id = event["id"]
        if not isinstance(delivery_id, str) or not delivery_id or "\x00" in delivery_id:
            raise ValueError("invalid event ID")
    except (ValueError, KeyError, TypeError):
        delivery_id = "invalid:" + sha256(record.value or b"").hexdigest()

    async with locked_delivery(delivery_id) as conn:
        cursor = await conn.execute(
            "SELECT 1 FROM processed_messages WHERE handler = %s AND event_id = %s", (handler, delivery_id),
        )
        if await cursor.fetchone():
            await conn.execute("DELETE FROM payment_delivery WHERE delivery_id = %s", (delivery_id,))
            return
        await conn.execute(
            """
            INSERT INTO payment_delivery (delivery_id, topic, message_key, message_value, headers)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
            """,
            (delivery_id, record.topic, record.key, record.value,
             Jsonb([(name, value.hex() if value is not None else None) for name, value in record.headers])),
        )
        cursor = await conn.execute(
            """
            SELECT attempts, quarantined_at, reason, extract(epoch FROM retry_at - clock_timestamp()) AS wait_seconds
            FROM payment_delivery WHERE delivery_id = %s
            """, (delivery_id,),
        )
        state = await cursor.fetchone()
        if state["quarantined_at"] is not None:
            return

        if state["attempts"] >= config.PAYMENT_MAX_ATTEMPTS:
            await conn.execute(
                "UPDATE payment_delivery SET quarantined_at = clock_timestamp() WHERE delivery_id = %s",
                (delivery_id,),
            )
            log("payment.quarantined", event_id=delivery_id)
            return

        delay = config.PAYMENT_RETRY_SECONDS if state["reason"] == "attempt interrupted" else 0
        await asyncio.sleep(max(delay, float(state["wait_seconds"])))
        attempt = state["attempts"]
        while True:
            attempt += 1
            await conn.execute(
                """
                UPDATE payment_delivery SET attempts = %s, reason = 'attempt interrupted',
                    retry_at = clock_timestamp() + %s * interval '1 second' WHERE delivery_id = %s
                """, (attempt, config.PAYMENT_RETRY_SECONDS, delivery_id),
            )
            try:
                if delivery_id.startswith("invalid:"):
                    raise ValueError("invalid payment event envelope")
                await handle(record)
            except Exception as exc:
                reason = f"{type(exc).__name__}: {exc}".replace("\x00", "")[:500]
                await conn.execute(
                    """
                    UPDATE payment_delivery SET reason = %s,
                        retry_at = clock_timestamp() + %s * interval '1 second' WHERE delivery_id = %s
                    """, (reason, config.PAYMENT_RETRY_SECONDS, delivery_id),
                )
                log("payment.retry_failed", event_id=delivery_id, attempt=attempt, reason=reason)
                if attempt < config.PAYMENT_MAX_ATTEMPTS:
                    await asyncio.sleep(config.PAYMENT_RETRY_SECONDS)
                    continue
                break
            else:
                await conn.execute("DELETE FROM payment_delivery WHERE delivery_id = %s", (delivery_id,))
                return

        await conn.execute(
            "UPDATE payment_delivery SET quarantined_at = clock_timestamp() WHERE delivery_id = %s", (delivery_id,),
        )
        log("payment.quarantined", event_id=delivery_id)


async def replay(delivery_id):
    async with locked_delivery(delivery_id) as conn:
        cursor = await conn.execute(
            "SELECT * FROM payment_delivery WHERE delivery_id = %s AND quarantined_at IS NOT NULL", (delivery_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            raise SystemExit(f"No quarantined message: {delivery_id}")
        async with await broker.start_producer() as producer:
            await producer.send_and_wait(
                row["topic"], key=row["message_key"], value=row["message_value"],
                headers=[(name, bytes.fromhex(value) if value is not None else None) for name, value in row["headers"]],
            )
        await conn.execute(
            """
            UPDATE payment_delivery SET attempts = 0, reason = NULL, quarantined_at = NULL,
                retry_at = clock_timestamp() WHERE delivery_id = %s
            """, (delivery_id,),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("event_id")
    asyncio.run(replay(parser.parse_args().event_id))
