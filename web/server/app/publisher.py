import asyncio

from opentelemetry.trace import SpanKind

from . import background, broker, config, db, telemetry
from .faults import fault
from .jsonlog import log


BATCH_SIZE = 10
POLL_INTERVAL = 1.0


async def publish_batch(producer) -> int:
    published = 0

    async with db.connection() as conn:
        async with conn.transaction():

            cursor = await conn.execute(
                """
                SELECT
                    id,
                    topic,
                    event_type,
                    aggregate_id,
                    aggregate_version,
                    payload,
                    occurred_at,
                    trace_context
                FROM outbox
                WHERE published_at IS NULL
                ORDER BY occurred_at, id
                LIMIT %s
                FOR UPDATE SKIP LOCKED
                """,
                (BATCH_SIZE,),
            )

            events = await cursor.fetchall()

            for row in events:
                event = {
                    "id": row["id"],
                    "type": row["event_type"],
                    "aggregate_id": row["aggregate_id"],
                    "aggregate_version": row["aggregate_version"],
                    "payload": row["payload"],
                    "occurred_at": row["occurred_at"].isoformat(),
                }
                # Admission telemetry uses the shared C01 event schema directly.
                payload = row["payload"] if row["topic"] == config.TOPIC_TICKET_TELEMETRY else event

                fault("publisher_before_send")

                with telemetry.tracer.start_as_current_span(
                    "payment.kafka publish",
                    context=telemetry.propagator.extract(row["trace_context"] or {}),
                    kind=SpanKind.PRODUCER,
                    attributes={"messaging.destination.name": row["topic"], "messaging.message.id": row["id"]},
                ):
                    headers = telemetry.carrier()
                    if row["event_type"].startswith("payment."):
                        subject = "users" if row["topic"] == config.TOPIC_NOTIFICATIONS else "bookings"
                        headers.update({
                            "content-type": "application/json",
                            "ce_specversion": "1.0",
                            "ce_id": event["id"],
                            "ce_type": event["type"],
                            "ce_source": "urn:c01:web:payments",
                            "ce_subject": f"{subject}/{event['aggregate_id']}",
                            "ce_time": event["occurred_at"],
                        })
                    await broker.send(producer, topic=row["topic"], key=row["aggregate_id"], value=payload, headers=headers)

                await conn.execute(
                    """
                    UPDATE outbox
                    SET published_at = clock_timestamp()
                    WHERE id = %s
                      AND published_at IS NULL
                    """,
                    (row["id"],),
                )

                published += 1

    return published


async def wait_or_stop(
    stop: asyncio.Event, seconds: float
) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def main(stop: asyncio.Event) -> None:
    await db.open_pool()
    producer = None

    try:
        producer = await broker.start_producer()
        log("publisher.started")

        while not stop.is_set():
            try:
                count = await publish_batch(producer)

                if count:
                    log("publisher.batch", count=count)
                else:
                    await wait_or_stop(stop, POLL_INTERVAL)

            except Exception as exc:
                log("publisher.error", error=str(exc))
                await wait_or_stop(stop, 2.0)

    finally:
        if producer is not None:
            await producer.stop()

        await db.close_pool()
        log("publisher.stopped")


if __name__ == "__main__":
    background.run(main)
