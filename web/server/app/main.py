"""The API process (app-a, app-b): `uvicorn app.main:app --host 0.0.0.0 --port 8000`.

Your work goes into new modules that you include below. Where each lab plugs in:
  TODO (O1.4, O1.5) routers of your topic: the main operation and the list with a cursor
  TODO (O2.1-O2.3)  invariant under concurrency, idempotency keys, fault("after_commit_before_response")
  TODO (O3.1-O3.3)  login and logout, access to objects, staff function, CORS for CLIENT_ORIGIN
  TODO (O6.3)       SIGTERM: lifecycle.start_draining(), finish started requests
The contract of all routes is your openapi.yaml (start from openapi.example.yaml).
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import (
    auth, cache, config, db, gateway_registry, metrics, middleware, notification_feed, payments, problems, service, sessions, telemetry,
    ws_tickets,
)
from .csrf import CsrfGuard
from .jsonlog import log


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.open_pool()
    session_cleanup = asyncio.create_task(sessions.purge_forever())
    notification_cleanup = asyncio.create_task(notification_feed.prune_forever())

    log("app.started")
    try:
        yield
    finally:
        session_cleanup.cancel()
        notification_cleanup.cancel()
        with suppress(asyncio.CancelledError):
            await session_cleanup
        with suppress(asyncio.CancelledError):
            await notification_cleanup
        await cache.close()
        await db.close_pool()

    log("app.stopped")


# The contract is openapi.yaml of your repository, so the generated schema routes are off.
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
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
app.include_router(payments.router)
app.include_router(notification_feed.router)
app.include_router(gateway_registry.router)
app.include_router(ws_tickets.router)
telemetry.install(app)
# app.include_router(your_module.router)
