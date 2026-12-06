"""Combined Web API for catalog, holds, payments, notifications and seats."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import (
    auth, cache, catalog, config, db, gateway_registry, holds, idempotency,
    lifecycle, metrics, middleware, notification_feed, payments, problems,
    seats, service, sessions, telemetry, tickets, waitlist_returns, ws_tickets,
)
from .csrf import CsrfGuard
from .jsonlog import log


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.open_pool()
    lifecycle.install_sigterm()
    tasks = [
        asyncio.create_task(holds.sweep_forever()),
        asyncio.create_task(idempotency.purge_forever()),
        asyncio.create_task(sessions.purge_forever()),
        asyncio.create_task(notification_feed.prune_forever()),
    ]
    log("app.started")
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        await cache.close()
        await db.close_pool()
        log("app.stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(lifecycle.DrainGuard)
app.add_middleware(CsrfGuard)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.CLIENT_ORIGIN],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Idempotency-Key", "If-Match", "X-Request-ID", "traceparent", "tracestate"],
    expose_headers=["Location", "ETag", "Retry-After", "X-Request-ID", "X-Instance", "Idempotent-Replayed"],
)
middleware.install(app)
problems.install(app)
app.include_router(service.router)
app.include_router(metrics.router)
app.include_router(auth.router)
app.include_router(catalog.router)
app.include_router(seats.router)
app.include_router(holds.router)
app.include_router(tickets.router)
app.include_router(waitlist_returns.router)
app.include_router(payments.router)
app.include_router(notification_feed.router)
app.include_router(gateway_registry.router)
app.include_router(ws_tickets.router)
telemetry.install(app)
