"""Run the checks.yaml C01 scenario twice against a fresh or existing Compose stack."""

import os
import time

import httpx


def main():
    web_base = os.getenv("WEB_BASE", "http://127.0.0.1:8080")
    dpc_base = os.getenv("DPC_BASE", "http://127.0.0.1:8000")
    token = os.getenv("API_TOKEN", "dev-token")
    headers = {"Authorization": f"Bearer {token}"}
    scan_id = "teacher-c01-demo-scan"
    body = {"scan_id": scan_id, "ticket_id": "tkt-demo-1", "gate": "gate-1",
            "sector_id": "e2e-sector-jazz", "event_time": "2035-06-01T16:30:00.000Z"}
    with httpx.Client(base_url=web_base, timeout=10, trust_env=False) as web, \
         httpx.Client(base_url=dpc_base, timeout=10, trust_env=False) as dpc:
        login = web.post("/v1/auth/login", json={"login": "alice@example.invalid", "password": "alice-pass"})
        assert login.status_code == 200, login.text
        initial = dpc.get("/v1/sector/e2e-sector-jazz", headers=headers).json()["inside"]
        already_processed = dpc.get(f"/v1/scans/{scan_id}", headers=headers).status_code == 200
        expected_inside = initial if already_processed else initial + 1
        for attempt in (1, 2):
            booking = web.get("/v1/holds/bk-demo-1")
            assert booking.status_code == 200 and booking.json()["status"] == "confirmed", booking.text
            accepted = dpc.post("/v1/scans", headers=headers, json=body)
            assert accepted.status_code == 202, accepted.text
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                result = dpc.get(f"/v1/scans/{scan_id}", headers=headers)
                if result.status_code == 200 and result.json()["state"] in ("done", "rejected", "failed"):
                    break
                time.sleep(0.1)
            assert result.status_code == 200 and result.json()["state"] == "done" and result.json()["decision"]["accepted"], result.text
            sector = dpc.get("/v1/sector/e2e-sector-jazz", headers=headers)
            assert sector.status_code == 200 and sector.json()["invariant_ok"], sector.text
            assert sector.json()["inside"] == expected_inside, sector.text
            print(f"PASS scenario run {attempt}: scan={result.json()['state']}, inside={sector.json()['inside']}")


if __name__ == "__main__":
    main()
