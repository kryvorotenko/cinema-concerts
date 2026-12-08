"""Reproducible full-queue/health probe for the running DPC API configuration."""
import asyncio
import json
import os
import statistics
import time
import uuid

import httpx


async def main():
    base = os.getenv("DPC_BASE", "http://localhost:8000")
    clients = int(os.getenv("DPC_LOAD_CLIENTS", "20"))
    for _ in range(60):
        try:
            if httpx.get(base + "/health", timeout=2, trust_env=False).status_code == 200:
                break
        except httpx.RequestError:
            pass
        await asyncio.sleep(0.5)
    else:
        raise RuntimeError("DPC API did not become healthy before the load test")
    token = os.getenv("API_TOKEN", "dev-token")
    sector = os.getenv("DPC_LOAD_SECTOR", "e2e-sector-jazz")
    limits = httpx.Limits(max_connections=max(100, clients), max_keepalive_connections=max(100, clients))
    async with httpx.AsyncClient(base_url=base, headers={"Authorization": f"Bearer {token}"},
                                 timeout=10, limits=limits, trust_env=False) as client:
        prefix = str(uuid.uuid4())
        async def send(i, batch):
            return await client.post("/v1/scans", json={
                "scan_id": f"{prefix}-{batch}-{i}", "ticket_id": f"dpc-test-ticket-{i}",
                "ticket_code": f"dpc-test-code-{i}", "gate": "test-gate",
                "sector_id": sector, "event_time": "2026-11-20T12:00:00.000Z"})
        health_ms = []
        responses = []
        deadline = time.monotonic() + 5
        async def health_probe():
            async with httpx.AsyncClient(base_url=base, timeout=10, trust_env=False) as health_client:
                while time.monotonic() < deadline:
                    t = time.monotonic()
                    r = await health_client.get("/health")
                    assert r.status_code == 200
                    health_ms.append((time.monotonic() - t) * 1000)
                    await asyncio.sleep(0.03)
        async def load():
            batch = 0
            while time.monotonic() < deadline:
                responses.extend(await asyncio.gather(*(send(i, batch) for i in range(10, 10 + clients))))
                batch += 1
                await asyncio.sleep(0.05)
        await asyncio.gather(asyncio.to_thread(lambda: asyncio.run(health_probe())), load())
        accepted = sum(r.status_code == 202 for r in responses)
        refused = [r for r in responses if r.status_code == 429]
        codes = {code: sum(r.status_code == code for r in responses)
                 for code in sorted({r.status_code for r in responses})}
        assert refused and accepted, codes
        assert all(r.headers.get("Retry-After") == "1" for r in refused)
        p95 = statistics.quantiles(health_ms, n=100, method="inclusive")[94]
        result = {"duration_s": 5, "capacity": int(os.getenv("QUEUE_CAPACITY", "50")),
                  "workers": int(os.getenv("WORKERS", "4")), "concurrent_clients": clients,
                  "accepted": accepted, "refused_429": len(refused), "health_samples": len(health_ms),
                  "health_p95_ms": round(p95, 2), "status_counts": codes}
        print(json.dumps(result))
        assert p95 <= 100, result


if __name__ == "__main__":
    asyncio.run(main())
