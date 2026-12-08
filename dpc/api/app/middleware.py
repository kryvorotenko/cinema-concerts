"""Request IDs, JSON request logs and latency metrics for public API calls.

/health uses a small ASGI response to stay responsive under queue saturation.
/metrics is logged but excluded from request latency histograms.
"""

import hmac
import json
import re
import time
import unicodedata
import uuid

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import RequestResponseEndpoint
from starlette.types import ASGIApp, Receive, Scope, Send

from . import config, metrics, problems, scans
from .jsonlog import log

_SANE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_SERVICE = {"/health", "/metrics", "/metrics/prom"}
_HEALTH_BODY = json.dumps({"status": "ok", "instance": config.INSTANCE}, separators=(",", ":")).encode()


class FastHealth:
    """Answer liveness without routing, validation, logging or a database connection."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "GET" or scope["path"] != "/health":
            await self.app(scope, receive, send)
            return
        incoming = next((value.decode("latin-1") for name, value in scope["headers"]
                         if name == b"x-request-id"), "")
        request_id = incoming if _SANE_ID.match(incoming) else str(uuid.uuid4())
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(_HEALTH_BODY)).encode()),
            (b"x-instance", config.INSTANCE.encode()),
            (b"x-request-id", request_id.encode()),
        ]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": _HEALTH_BODY})


async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _SANE_ID.match(incoming) else str(uuid.uuid4())
    request.state.request_id = request_id

    started = time.perf_counter()
    status = 500
    fast_rejected = False
    metrics.request_started()
    try:
        try:
            path = request.url.path
            if any(unicodedata.category(char) in ("Cc", "Cs") for char in path):
                response = problems.Problem(404, "not-found", "Resource not found").response(request.url.path)
            elif request.method == "POST" and path == "/v1/scans" and scans.runtime.accepting:
                scheme, _, token = request.headers.get("authorization", "").partition(" ")
                if (scheme.lower() == "bearer" and hmac.compare_digest(token.encode(), config.API_TOKEN.encode())
                        and scans.runtime.queue.full()):
                    scans.runtime.refused += 1
                    fast_rejected = True
                    response = problems.Problem(
                        429, "queue-full", "Scan queue is full", headers={"Retry-After": "1"}
                    ).response(path)
                else:
                    response = await call_next(request)
            else:
                response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 - the answer is built here, so it gets the headers below
            response = problems.crash(request, exc)
        status = response.status_code
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
        route = "/v1/scans" if fast_rejected else getattr(request.scope.get("route"), "path", "unmatched")
        metrics.request_finished(status, elapsed_ms, count_latency=route not in _SERVICE)
        log(
            "http.request",
            request_id=request_id,
            method=request.method,
            route=route,
            status=status,
            duration_ms=round(elapsed_ms, 1),
        )

    response.headers["X-Request-ID"] = request_id
    response.headers["X-Instance"] = config.INSTANCE
    return response


def install(app: FastAPI) -> None:
    app.middleware("http")(observe)
