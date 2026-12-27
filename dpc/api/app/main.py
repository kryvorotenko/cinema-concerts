"""Спільний DPC API: сканування, розклад, сектори, обчислення, звіти, панель та координація."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import compute, config, coordination, db, middleware, panel, problems, reports, service, scans
from .jsonlog import log


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.open_pool()
    await scans.runtime.start()
    log("api.started")

    yield

    await scans.runtime.stop()
    await db.close_pool()
    log("api.stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
middleware.install(app)
app.add_middleware(middleware.FastHealth)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.CLIENT_ORIGIN],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    expose_headers=["Location", "Retry-After", "X-Request-ID"],
)
problems.install(app)
app.include_router(service.router)
app.include_router(scans.router)
app.include_router(scans.internal_router)
app.include_router(compute.router)
app.include_router(coordination.router)
app.include_router(coordination.coordinator_router)
app.include_router(coordination.web_router)
app.include_router(reports.router)
app.include_router(panel.router)
