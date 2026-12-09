"""Event handler for payment requests."""

import asyncio
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from opentelemetry.trace import SpanKind

from . import background, broker, config, db, payment_delivery, payment_worker_repository, telemetry
from .faults import fault
from .jsonlog import log


HANDLER = "payment-worker"


def charge(operation: dict) -> dict:
    request = Request(
        f"{config.EXTERNAL_URL.rstrip('/')}/charge",
        data=json.dumps({
            "operation_id": operation["id"],
            "booking_id": operation["booking_id"],
            "amount_cents": operation["amount_cents"],
            "currency": operation["currency"],
        }).encode(),
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": operation["id"],
            **telemetry.carrier(),
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
    except HTTPError as exc:
        if exc.code == 503:
            raise payment_delivery.TransientDeliveryError("payment provider temporarily unavailable") from exc
        raise
    except (URLError, TimeoutError) as exc:
        raise payment_delivery.TransientDeliveryError("payment provider temporarily unavailable") from exc

    if result.get("status") not in ("accepted", "rejected"):
        raise RuntimeError(f"unexpected payment response: {result}")

    return result


async def handle(record) -> None:
    event = json.loads(record.value)

    if event.get("type") != "payment.requested":
        return

    event_id = event["id"]
    operation_id = event["payload"]["operation_id"]

    operation = await payment_worker_repository.start(event_id, operation_id, HANDLER)
    if operation is None:
        return

    if operation["status"] == "pending" and not operation["chargeable"]:
        result = {
            "status": "rejected",
            "reason": "hold_unavailable",
        }
    else:
        with telemetry.tracer.start_as_current_span("payment.simulator POST /charge", kind=SpanKind.CLIENT):
            result = await asyncio.to_thread(charge, operation)
        fault("after_external_before_commit")

    status = await payment_worker_repository.complete(event_id, operation_id, operation, result, HANDLER)
    if status is None:
        return

    log("payment.processed", operation_id=operation_id, status=status)


async def handle_traced(record) -> None:
    headers = {name: value.decode("utf-8", errors="replace") for name, value in record.headers
               if name in ("traceparent", "tracestate") and value is not None}
    with telemetry.tracer.start_as_current_span(
        "payment.kafka process", context=telemetry.propagator.extract(headers), kind=SpanKind.CONSUMER,
        attributes={"messaging.destination.name": record.topic},
    ):
        await handle(record)


async def consume(record) -> None:
    await payment_delivery.process(record, HANDLER, handle_traced)


async def main(stop: asyncio.Event) -> None:
    if config.PAYMENT_MAX_ATTEMPTS < 1 or not 0 < config.PAYMENT_RETRY_SECONDS < float("inf"):
        raise ValueError("Payment retry limit and delay must be positive")
    await db.open_pool()

    task = asyncio.create_task(
        broker.consume(
            config.TOPIC_DOMAIN_EVENTS,
            config.GROUP_ID,
            consume,
        )
    )
    stopping = asyncio.create_task(stop.wait())

    log("worker.started")

    try:
        done, _ = await asyncio.wait(
            (task, stopping),
            return_when=asyncio.FIRST_COMPLETED,
        )

        if task in done:
            await task
    finally:
        task.cancel()
        stopping.cancel()

        await asyncio.gather(
            task,
            stopping,
            return_exceptions=True,
        )

        await db.close_pool()
        log("worker.stopped")


if __name__ == "__main__":
    background.run(main)
