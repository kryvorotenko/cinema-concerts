"""Send every requestBody example in the checked-in OpenAPI files."""

import os
import uuid
from pathlib import Path

import httpx
import yaml


ROOT = Path(__file__).resolve().parents[1]
WEB = os.getenv("WEB_BASE", "http://127.0.0.1:8080")
DPC = os.getenv("DPC_BASE", "http://127.0.0.1:8000")


def check(response, status, *required_headers):
    assert response.status_code == status, (response.status_code, response.text)
    for header in required_headers:
        assert response.headers.get(header), (header, response.status_code, response.text)


def main():
    web_spec = yaml.safe_load((ROOT / "web/openapi.yaml").read_text(encoding="utf-8"))
    pay_spec = yaml.safe_load((ROOT / "web/openapi.payments.yaml").read_text(encoding="utf-8"))
    dpc_spec = yaml.safe_load((ROOT / "dpc/openapi.yaml").read_text(encoding="utf-8"))
    with httpx.Client(base_url=WEB, timeout=30, trust_env=False) as web, \
         httpx.Client(base_url=DPC, timeout=30, trust_env=False) as dpc:
        login_examples = web_spec["paths"]["/v1/auth/login"]["post"]["requestBody"]["content"]["application/json"]["examples"]
        for name, example in login_examples.items():
            response = web.post("/v1/auth/login", json=example["value"])
            check(response, 200, "set-cookie")
            assert "session=" in response.headers["set-cookie"]
            print("PASS login", name, "Set-Cookie")
        web.post("/v1/auth/login", json=login_examples["user"]["value"])
        hold_examples = web_spec["paths"]["/v1/holds"]["post"]["requestBody"]["content"]["application/json"]["examples"]
        normal_hold = None
        for name, example in hold_examples.items():
            key = str(uuid.uuid4())
            response = web.post("/v1/holds", json=example["value"], headers={"Idempotency-Key": key})
            if name == "scarce" and response.status_code == 409:
                assert response.json()["type"].endswith("not-enough-seats")
            elif name in ("normal", "scarce"):
                check(response, 201, "location", "etag")
                if name == "normal":
                    normal_hold = response.json()["id"]
                    replay = web.post("/v1/holds", json=example["value"], headers={"Idempotency-Key": key})
                    check(replay, 201, "location", "etag", "idempotent-replayed")
                    assert replay.json()["id"] == normal_hold
            elif name == "missing":
                check(response, 404)
            else:
                check(response, 422)  # explicit-seats is off on a clean start
            print("PASS hold", name, response.status_code)
        patch_example = web_spec["paths"]["/v1/holds/{id}"]["patch"]["requestBody"]["content"]["application/json"]["examples"]["normal"]["value"]
        response = web.patch(f"/v1/holds/{normal_hold}", json=patch_example)
        check(response, 200, "etag")
        print("PASS hold PATCH normal", response.status_code)
        response = web.post("/v1/holds", json=hold_examples["normal"]["value"])
        check(response, 400)
        print("PASS missing Idempotency-Key", response.status_code)
        payment_example = pay_spec["paths"]["/v1/holds/{id}/payments"]["post"]["requestBody"]["content"]["application/json"]["examples"]["normal"]["value"]
        response = web.post(f"/v1/holds/{normal_hold}/payments", json=payment_example, headers={"Idempotency-Key": str(uuid.uuid4())})
        check(response, 202, "location", "retry-after")
        print("PASS payment normal", response.status_code, "Location Retry-After")
        compute_example = dpc_spec["paths"]["/v1/compute"]["post"]["requestBody"]["content"]["application/json"]["examples"]["normal"]["value"]
        response = dpc.post("/v1/compute", json=compute_example, headers={"Authorization": "Bearer dev-token"})
        check(response, 200)
        print("PASS compute normal", response.status_code)
        scan_example = dpc_spec["paths"]["/v1/scans"]["post"]["requestBody"]["content"]["application/json"]["examples"]["normal"]["value"].copy()
        scan_example["scan_id"] = str(uuid.uuid4())
        response = dpc.post("/v1/scans", json=scan_example, headers={"Authorization": "Bearer dev-token"})
        check(response, 202, "location")
        assert response.headers["location"] == f"/v1/scans/{scan_example['scan_id']}"
        replay = dpc.post("/v1/scans", json=scan_example, headers={"Authorization": "Bearer dev-token"})
        check(replay, 202, "location")
        assert replay.headers["location"] == response.headers["location"]
        print("PASS scan normal and replay", response.status_code, "Location")


if __name__ == "__main__":
    main()
