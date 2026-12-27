"""DPC scan admission, ticket verification and bounded worker runtime."""

import asyncio
import random
from contextlib import suppress

import httpx
import ray

from . import config, metrics, scan_repository
from .admission_repository import apply_decision
from .jsonlog import log
from .problems import Problem
from .queueing import AdmissionQueue
from .scan_models import AdmissionResult, ScanInput, TicketResult


class Runtime:
    def __init__(self) -> None:
        self.queue = AdmissionQueue(config.QUEUE_CAPACITY)
        self.accepting = False
        self.busy = 0
        self.refused = 0
        self.tasks: list[asyncio.Task[None]] = []
        self.http = httpx.AsyncClient(timeout=config.TICKET_CHECK_TIMEOUT_S)

    async def start(self) -> None:
        if config.WORKERS < 1:
            raise ValueError("WORKERS must be positive")
        if config.TICKET_CHECK_MODE not in ("web", "fixture"):
            raise ValueError("TICKET_CHECK_MODE must be web or fixture")
        if config.RESOURCE_MODE == "unprotected" and config.TICKET_CHECK_MODE != "fixture":
            raise ValueError("unsafe mode requires fixture tickets")
        if config.EXECUTION == "ray":
            await asyncio.to_thread(ray.init, address=config.RAY_ADDRESS, ignore_reinit_error=True)
        elif config.EXECUTION != "local":
            raise ValueError("EXECUTION must be local or ray")
        self.accepting = True
        self.tasks = [asyncio.create_task(self.worker(i)) for i in range(config.WORKERS)]
        metrics.gauge("queue_length", lambda: self.queue.queue.qsize())
        metrics.gauge("queue_capacity", lambda: self.queue.queue.maxsize)
        metrics.gauge("workers_busy", lambda: self.busy)
        metrics.gauge("scans_refused_total", lambda: self.refused)

    async def stop(self) -> None:
        self.accepting = False
        await self.queue.queue.join()
        for task in self.tasks:
            task.cancel()
        for task in self.tasks:
            with suppress(asyncio.CancelledError):
                await task
        await self.http.aclose()
        if config.EXECUTION == "ray":
            await asyncio.to_thread(ray.shutdown)

    async def worker(self, number: int) -> None:
        while True:
            scan_id = await self.queue.queue.get()  # asyncio suspends on an empty queue
            self.busy += 1
            try:
                if config.EXECUTION == "ray":
                    await process_ray(scan_id)
                else:
                    await process(scan_id, self.http)
            except Exception as exc:
                log("scan.worker_error", scan_id=scan_id, error=type(exc).__name__, worker=number)
                try:
                    await scan_repository.mark_failed(scan_id, type(exc).__name__)
                except Exception as persist_error:
                    log("scan.failure_persist_error", scan_id=scan_id, error=type(persist_error).__name__)
            finally:
                self.busy -= 1
                self.queue.queue.task_done()


runtime = Runtime()


async def verify_ticket(row: dict, client: httpx.AsyncClient) -> TicketResult:
    # Slow external check is strictly outside the sector transaction.
    await asyncio.sleep(random.uniform(config.TICKET_CHECK_MIN_MS, config.TICKET_CHECK_MAX_MS) / 1000)
    if config.TICKET_CHECK_MODE == "fixture":
        ticket = await scan_repository.fixture_ticket(row["ticket_code"])
        return TicketResult(**ticket) if ticket else TicketResult(ticket_id=row["ticket_id"], performance_id="", valid=False)
    response = await client.get(
        f"{config.WEB_API_URL.rstrip('/')}/v1/tickets/{row['ticket_code']}",
        headers={"Authorization": f"Bearer {config.WEB_API_TOKEN}"},
    )
    if response.status_code == 404:
        return TicketResult(ticket_id=row["ticket_id"], performance_id="", valid=False)
    response.raise_for_status()
    return TicketResult.model_validate(response.json())


async def process(scan_id: str, client: httpx.AsyncClient) -> None:
    row = await scan_repository.mark_processing(scan_id)
    if row is None:
        return
    ticket = await verify_ticket(row, client)
    await apply_decision(row, ticket)


async def process_ray(scan_id: str) -> None:
    from .ray_tasks import scan_task

    row = await scan_repository.mark_processing(scan_id)
    if row is None:
        return
    # Ray receives only validation inputs. It calls the API to accept the result.
    ref = scan_task.remote({key: row[key] for key in ("id", "ticket_id", "ticket_code")})
    await asyncio.to_thread(ray.get, ref)


async def accept_ray_result(payload: AdmissionResult):
    if config.EXECUTION != "ray":
        raise Problem(404, "not-found", "Receiver unavailable")
    row = await scan_repository.get_scan(payload.scan_id)
    if row is None or row["state"] not in ("processing", "done", "rejected"):
        raise Problem(409, "scan-not-processing", "Scan is not processing")
    return await apply_decision(row, payload.ticket)


async def submit_scan(payload: ScanInput):
    if not runtime.accepting:
        raise Problem(503, "stopping", "Service is stopping", headers={"Retry-After": "1"})
    if payload.event_time.tzinfo is None:
        raise Problem(400, "invalid-event-time", "event_time must have a timezone")
    ticket_code = payload.ticket_code or payload.ticket_id
    try:
        with runtime.queue.reserve() as enqueue:
            previous_state = await scan_repository.create_or_replay(payload, ticket_code)
            if previous_state is not None:
                return {"scan_id": payload.scan_id, "state": previous_state}
            enqueue(payload.scan_id)
    except asyncio.QueueFull:
        runtime.refused += 1
        raise Problem(429, "queue-full", "Scan queue is full", headers={"Retry-After": "1"}) from None
    return {"scan_id": payload.scan_id, "state": "queued"}


async def get_scan(scan_id: str):
    row = await scan_repository.get_scan(scan_id)
    if row is None:
        raise Problem(404, "scan-not-found", "Scan not found")
    return row


async def get_sector(sector_id: str):
    row = await scan_repository.get_sector(sector_id)
    if row is None:
        raise Problem(404, "sector-not-found", "Sector not found")
    row["invariant_ok"] = 0 <= row["inside"] <= row["capacity"]
    return row


async def list_sectors():
    return await scan_repository.list_sectors()


async def list_performances():
    return await scan_repository.list_performances()
