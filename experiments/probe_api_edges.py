"""Probe malformed public API inputs inside the shared Compose network.

docker compose cp experiments/probe_api_edges.py api:/tmp/probe_api_edges.py
docker compose exec -T api python /tmp/probe_api_edges.py
"""

import asyncio
import base64
import json
import os
from datetime import datetime, timezone
from uuid import uuid4

import httpx


EXPECTED = {
    "web-login-nul": 422, "web-login-password-nul": 401,
    "web-login-malformed": 400, "web-hold-malformed": 400,
    "web-hold-category-nul": 422, "web-hold-seat-nul": 422,
    "web-cursor-nul": 400, "web-cursor-long": 400, "web-app-hold-path-nul": 404,
    "web-forged-cursor-nul-id": 400,
    "web-app-categories-path-nul": 404, "web-app-seat-path-nul": 404,
    "web-app-payment-path-nul": 404, "web-app-operation-path-nul": 404,
    "web-notifications-overflow": 422, "web-sse-invalid-cursor": 422,
    "dpc-waitlist-id-nul": 400, "dpc-waitlist-id-long": 400,
    "dpc-waitlist-malformed": 400, "dpc-scan-malformed": 400, "dpc-compute-malformed": 400,
    "dpc-waitlist-performance-nul": 400,
    "dpc-waitlist-buyer-nul": 400, "dpc-scan-path-nul": 404,
    "dpc-sector-path-nul": 404, "dpc-internal-assignment-path-nul": 404,
    "dpc-internal-reserve-nul": 400, "dpc-internal-register-overflow": 400,
    "dpc-internal-register-nul": 400, "dpc-internal-admission-nul": 400,
    "dpc-compute-zero": 400, "dpc-compute-mismatch": 400,
}


async def main() -> None:
    headers = {"Authorization": "Bearer " + os.environ["API_TOKEN"]}
    async with httpx.AsyncClient(base_url="http://nginx", timeout=10) as web, httpx.AsyncClient(
        base_url="http://app-a:8000", timeout=10
    ) as app, httpx.AsyncClient(base_url="http://127.0.0.1:8000", headers=headers, timeout=10) as dpc:
        for client in (web, app):
            response = await client.post(
                "/v1/auth/login", json={"login": "alice@example.invalid", "password": "alice-pass"}
            )
            assert response.status_code == 200, response.text

        cases = [
            ("web-login-nul", web, "POST", "/v1/auth/login",
             {"login": "alice\x00@example.invalid", "password": "x"}, {}),
            ("web-login-malformed", web, "POST", "/v1/auth/login", b'{"login":', {}),
            ("web-login-password-nul", web, "POST", "/v1/auth/login",
             {"login": "alice@example.invalid", "password": "x\x00"}, {}),
            ("web-hold-malformed", web, "POST", "/v1/holds", b'{"category_id":',
             {"Idempotency-Key": "edge-" + uuid4().hex}),
            ("web-hold-category-nul", web, "POST", "/v1/holds", {"category_id": "cat\x00-jazz-std", "seats": 1},
             {"Idempotency-Key": "edge-" + uuid4().hex}),
            ("web-hold-seat-nul", web, "POST", "/v1/holds", {"category_id": "cat-jazz-std", "seat_ids": ["seat\x00"]},
             {"Idempotency-Key": "edge-" + uuid4().hex}),
            ("web-cursor-nul", web, "GET", "/v1/holds?cursor=%00", None, {}),
            ("web-cursor-long", web, "GET", "/v1/holds?cursor=" + "A" * 513, None, {}),
            ("web-forged-cursor-nul-id", web, "GET", "/v1/holds?cursor=" + base64.urlsafe_b64encode(
                json.dumps({"t": datetime.now(timezone.utc).isoformat(), "i": "hold\x00bad"}).encode()
            ).decode().rstrip("="), None, {}),
            ("web-app-hold-path-nul", app, "GET", "/v1/holds/%00", None, {}),
            ("web-app-categories-path-nul", app, "GET", "/v1/events/%00/categories", None, {}),
            ("web-app-seat-path-nul", app, "GET", "/v1/categories/%00/seats", None, {}),
            ("web-app-payment-path-nul", app, "POST", "/v1/holds/%00/payments", {},
             {"Idempotency-Key": "edge-" + uuid4().hex}),
            ("web-app-operation-path-nul", app, "GET", "/v1/operations/%00", None, {}),
            ("web-notifications-overflow", web, "GET", "/v1/me/notifications?after=999999999999999999999999", None, {}),
            ("web-sse-invalid-cursor", web, "GET", "/v1/sse?after=-1", None, {}),
            ("dpc-waitlist-id-nul", dpc, "POST", "/v1/waitlist",
             {"waitlist_id": "edge\x00", "performance_id": "scr-jazz-1", "buyer_id": "usr-alice"}, {}),
            ("dpc-waitlist-id-long", dpc, "POST", "/v1/waitlist",
             {"waitlist_id": "x" * 129, "performance_id": "scr-jazz-1", "buyer_id": "usr-alice"}, {}),
            ("dpc-waitlist-malformed", dpc, "POST", "/v1/waitlist", b'{"waitlist_id":', {}),
            ("dpc-scan-malformed", dpc, "POST", "/v1/scans", b'{"scan_id":', {}),
            ("dpc-compute-malformed", dpc, "POST", "/v1/compute", b'{"a":', {}),
            ("dpc-waitlist-performance-nul", dpc, "POST", "/v1/waitlist",
             {"waitlist_id": "edge-" + uuid4().hex, "performance_id": "scr\x00-jazz-1", "buyer_id": "usr-alice"}, {}),
            ("dpc-waitlist-buyer-nul", dpc, "POST", "/v1/waitlist",
             {"waitlist_id": "edge-" + uuid4().hex, "performance_id": "scr-jazz-1", "buyer_id": "usr\x00-alice"}, {}),
            ("dpc-scan-path-nul", dpc, "GET", "/v1/scans/%00", None, {}),
            ("dpc-sector-path-nul", dpc, "GET", "/v1/sector/%00", None, {}),
            ("dpc-internal-assignment-path-nul", dpc, "GET", "/internal/waitlist/assignments/%00", None,
             {"Authorization": "Bearer " + os.environ["WEB_RESERVE_TOKEN"]}),
            ("dpc-internal-reserve-nul", dpc, "POST", "/internal/waitlist/reserves",
             {"web_reserve_id": "edge\x00", "performance_id": "scr-jazz-1", "seat_id": "seat-1"},
             {"Authorization": "Bearer " + os.environ["WEB_RESERVE_TOKEN"]}),
            ("dpc-internal-register-overflow", dpc, "POST", "/internal/coordinator/register",
             {"owner": "edge-owner", "generation": 2**64},
             {"Authorization": "Bearer " + os.environ["COORDINATOR_TOKEN"]}),
            ("dpc-internal-register-nul", dpc, "POST", "/internal/coordinator/register",
             {"owner": "edge\x00", "generation": 1},
             {"Authorization": "Bearer " + os.environ["COORDINATOR_TOKEN"]}),
            ("dpc-internal-admission-nul", dpc, "POST", "/internal/admission",
             {"scan_id": "edge\x00", "ticket": {"ticket_id": "x", "performance_id": "x", "valid": True}},
             {"Authorization": "Bearer " + os.environ["RECEIVER_TOKEN"]}),
            ("dpc-compute-zero", dpc, "POST", "/v1/compute",
             {"a": 0, "b": 90, "n": 0, "workers": 4, "method": "simpson", "order": 4}, {}),
            ("dpc-compute-mismatch", dpc, "POST", "/v1/compute",
             {"a": 0, "b": 90, "n": 100, "workers": 4, "method": "simpson", "order": 2}, {}),
        ]
        for label, client, method, path, body, extra in cases:
            try:
                content = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
                response = await client.request(
                    method, path, content=content, headers={"Content-Type": "application/json", **extra}
                )
                kind = response.headers.get("content-type", "")
                problem = response.json() if kind.startswith("application/problem+json") else {}
                print(label, response.status_code, problem.get("type", ""))
                assert response.status_code == EXPECTED[label], (label, response.status_code, response.text)
            except httpx.RequestError as exc:
                print(label, type(exc).__name__)
                raise


if __name__ == "__main__":
    asyncio.run(main())
