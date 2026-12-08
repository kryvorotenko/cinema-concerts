"""Exercise Web hold updates and DPC scan admission against seeded project APIs.

Run inside the api container: docker compose cp this file api:/tmp/probe_5xx.py,
then docker compose exec -T api python /tmp/probe_5xx.py.
"""

import asyncio
import json
import os
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4

import httpx


EXPECTED = {
    "web-normal": 200, "web-nul": 422, "web-surrogate": 422, "web-control": 422,
    "web-empty": 422, "web-long": 422, "web-wrong-type": 422, "web-extra": 422,
    "web-missing": 404, "web-foreign": 404, "web-nul-path": 400, "web-restore": 200,
    "dpc-normal": 202, "dpc-nul-scan_id": 400, "dpc-nul-ticket_id": 400,
    "dpc-nul-ticket_code": 400, "dpc-nul-gate": 400, "dpc-nul-sector_id": 400,
    "dpc-unicode-scan-id": 202, "dpc-unicode-location": 200,
    "dpc-control-scan-id": 400, "dpc-slash-scan-id": 400,
    "dpc-surrogate-ticket-id": 400, "dpc-naive-time": 400,
    "dpc-unknown-sector": 404, "dpc-duplicate": 202, "dpc-conflict": 409,
}


def inspect(label: str, response: httpx.Response) -> None:
    problem = response.json() if response.headers.get("content-type", "").startswith("application/problem+json") else {}
    print(label, response.status_code, problem.get("type", ""), response.headers.get("x-request-id", ""))
    assert response.status_code < 500, f"{label}: {response.status_code} {response.text}"
    assert response.status_code == EXPECTED[label], f"{label}: expected {EXPECTED[label]}, got {response.status_code}"


async def main() -> None:
    async with httpx.AsyncClient(base_url="http://nginx", timeout=15) as web, httpx.AsyncClient(
        base_url="http://127.0.0.1:8000", timeout=15,
        headers={"Authorization": "Bearer " + os.environ["API_TOKEN"]},
    ) as dpc:
        login = await web.post("/v1/auth/login", json={"login": "alice@example.invalid", "password": "alice-pass"})
        assert login.status_code == 200, login.text

        for label, body in (
            ("web-normal", {"holder_name": "Олена Тест"}),
            ("web-nul", {"holder_name": "Олена\x00Тест"}),
            ("web-surrogate", {"holder_name": "Олена\ud800Тест"}),
            ("web-control", {"holder_name": "Олена\nТест"}),
            ("web-empty", {"holder_name": ""}),
            ("web-long", {"holder_name": "А" * 101}),
            ("web-wrong-type", {"holder_name": 17}),
            ("web-extra", {"holder_name": "Олена", "status": "confirmed"}),
        ):
            inspect(label, await web.patch("/v1/holds/bk-demo-1", content=json.dumps(body).encode(),
                                           headers={"Content-Type": "application/json"}))
        inspect("web-missing", await web.patch("/v1/holds/no-such-hold", json={"holder_name": "Олена"}))
        inspect("web-foreign", await web.patch("/v1/holds/bk-demo-2", json={"holder_name": "Олена"}))
        inspect("web-nul-path", await web.patch("/v1/holds/%00", json={"holder_name": "Олена"}))
        inspect("web-restore", await web.patch("/v1/holds/bk-demo-1", json={"holder_name": "Аліса Коваль"}))

        stamp = datetime.now(timezone.utc).isoformat()
        baseline = {"scan_id": "probe-" + uuid4().hex, "ticket_id": "unknown-" + uuid4().hex,
                    "gate": "gate-1", "sector_id": "e2e-sector-jazz", "event_time": stamp}
        cases = [("dpc-normal", baseline)]
        for field in ("scan_id", "ticket_id", "ticket_code", "gate", "sector_id"):
            cases.append((f"dpc-nul-{field}", {**baseline, "scan_id": "probe-" + uuid4().hex,
                                                 field: "value\x00invalid"}))
        cases += [
            ("dpc-unicode-scan-id", {**baseline, "scan_id": "probe-😀-" + uuid4().hex}),
            ("dpc-control-scan-id", {**baseline, "scan_id": "probe-\n-" + uuid4().hex}),
            ("dpc-slash-scan-id", {**baseline, "scan_id": "probe-/-" + uuid4().hex}),
            ("dpc-surrogate-ticket-id", {**baseline, "scan_id": "probe-" + uuid4().hex,
                                          "ticket_id": "bad\ud800ticket"}),
        ]
        cases += [
            ("dpc-naive-time", {**baseline, "scan_id": "probe-" + uuid4().hex,
                                 "event_time": "2035-06-01T10:00:00"}),
            ("dpc-unknown-sector", {**baseline, "scan_id": "probe-" + uuid4().hex,
                                     "sector_id": "no-such-sector"}),
            ("dpc-duplicate", baseline),
            ("dpc-conflict", {**baseline, "ticket_id": "different"}),
        ]
        for label, body in cases:
            response = await dpc.post("/v1/scans", content=json.dumps(body).encode(),
                                      headers={"Content-Type": "application/json"})
            inspect(label, response)
            if label == "dpc-unicode-scan-id" and response.status_code == 202:
                location = response.headers["Location"]
                assert "%" in location and "😀" not in location, location
                inspect("dpc-unicode-location", await dpc.get(location))

        async def submit(index: int) -> int:
            body = {**baseline, "scan_id": "probe-" + uuid4().hex, "ticket_id": f"unknown-load-{index}-{uuid4().hex}"}
            return (await dpc.post("/v1/scans", json=body)).status_code

        results = await asyncio.gather(*(submit(i) for i in range(160)), return_exceptions=True)
        print("dpc-concurrent", dict(Counter(str(x) for x in results)))
        assert all(isinstance(x, int) and x in (202, 429) for x in results), results


if __name__ == "__main__":
    asyncio.run(main())
