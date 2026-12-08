"""Exercise public Web/DPC routes and validate responses against checked-in OpenAPI.

Run against the shared Compose stack: python experiments/check_openapi_runtime.py
Requires PyYAML, jsonschema and httpx on the host.
"""

import os
import uuid
from pathlib import Path

import httpx
import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPECS = {
    "web": yaml.safe_load((ROOT / "web/openapi.yaml").read_text(encoding="utf-8")),
    "payments": yaml.safe_load((ROOT / "web/openapi.payments.yaml").read_text(encoding="utf-8")),
    "dpc": yaml.safe_load((ROOT / "dpc/openapi.yaml").read_text(encoding="utf-8")),
}
checked = []
undocumented_bodies = []


def verify(spec_name, method, template, response):
    spec = SPECS[spec_name]
    operation = spec["paths"][template][method.lower()]
    responses = operation["responses"]
    declared = responses.get(str(response.status_code)) or responses.get(f"{response.status_code // 100}XX")
    assert declared is not None, f"{method} {template}: undocumented {response.status_code}: {response.text[:250]}"
    if "$ref" in declared:
        pointer = declared["$ref"].removeprefix("#/").split("/")
        for key in pointer:
            spec = spec[key]
        declared = spec
        spec = SPECS[spec_name]
    for header, definition in declared.get("headers", {}).items():
        if definition.get("required", False):
            assert response.headers.get(header), f"{method} {template} -> {response.status_code}: missing {header}"
    if response.status_code == 204:
        assert not response.content, (template, response.text)
    elif "content" in declared:
        kind = response.headers.get("content-type", "").split(";", 1)[0]
        assert kind in declared["content"], f"{template}: {kind} not in {list(declared['content'])}"
        schema = declared["content"][kind].get("schema")
        if schema:
            value = response.json() if kind.endswith("json") else response.text
            try:
                # Keep OpenAPI's component pointers in the same validation document.
                validation_schema = {"allOf": [schema], "components": spec.get("components", {})}
                jsonschema.Draft202012Validator(
                    validation_schema, format_checker=jsonschema.FormatChecker(),
                ).validate(value)
            except jsonschema.ValidationError as exc:
                raise AssertionError(f"{method} {template} -> {response.status_code}: {exc.message}") from exc
    elif response.content:
        undocumented_bodies.append(f"{method} {template} -> {response.status_code}")
    checked.append(f"{method} {template} -> {response.status_code}")
    return response


def call(client, spec, method, template, path, **kwargs):
    expected = kwargs.pop("expected", 200 if method == "GET" else None)
    response = verify(spec, method, template, client.request(method, path, **kwargs))
    if expected is not None:
        allowed = expected if isinstance(expected, tuple) else (expected,)
        assert response.status_code in allowed, f"{method} {path}: expected {expected}, got {response.status_code} {response.text[:200]}"
    return response


def main():
    auth = {"Authorization": "Bearer dev-token"}
    web_base = os.getenv("WEB_BASE", "http://127.0.0.1:8080")
    dpc_base = os.getenv("DPC_BASE", "http://127.0.0.1:8000")
    with httpx.Client(base_url=web_base, timeout=30, trust_env=False) as alice, \
         httpx.Client(base_url=web_base, timeout=30, trust_env=False) as staff, \
         httpx.Client(base_url=dpc_base, timeout=30, trust_env=False) as dpc:
        call(alice, "web", "POST", "/v1/auth/login", "/v1/auth/login",
             json={"login": "alice@example.invalid", "password": "alice-pass"})
        call(staff, "web", "POST", "/v1/auth/login", "/v1/auth/login",
             json={"login": "staff@example.invalid", "password": "staff-pass"})
        call(alice, "web", "POST", "/v1/ws-tickets", "/v1/ws-tickets", expected=201)
        for path in ("/v1/me/notifications", "/v1/me/notifications/head",
                     "/v1/me/notifications/snapshot", "/v1/me/presence"):
            call(alice, "web", "GET", path, path)
        for path in ("/health", "/ready", "/metrics", "/v1/me", "/v1/events",
                     "/v1/holds", "/v1/features"):
            call(alice, "web", "GET", path, path)
        call(alice, "web", "GET", "/v1/events/{id}/categories", "/v1/events/scr-jazz-1/categories")
        call(alice, "web", "GET", "/v1/holds/{id}", "/v1/holds/bk-demo-1")
        call(alice, "web", "GET", "/v1/categories/{id}/seats", "/v1/categories/cat-jazz-std/seats", expected=(200, 404))
        call(alice, "web", "GET", "/v1/tickets/{code}", "/v1/tickets/tkt-demo-1", headers=auth)
        call(alice, "web", "GET", "/v1/tickets/{code}", "/v1/tickets/no-such-ticket", headers=auth, expected=404)
        call(alice, "web", "GET", "/v1/me", "/v1/me", headers={"Cookie": "session=invalid"}, expected=401)

        key = uuid.uuid4().hex
        hold = call(alice, "web", "POST", "/v1/holds", "/v1/holds",
                    headers={"Idempotency-Key": key}, json={"category_id": "cat-jazz-std", "seats": 1})
        assert hold.status_code == 201, hold.text
        hold_id = hold.json()["id"]
        call(alice, "web", "GET", "/v1/holds/{id}", f"/v1/holds/{hold_id}")
        call(alice, "web", "PATCH", "/v1/holds/{id}", f"/v1/holds/{hold_id}",
             json={"holder_name": "OpenAPI probe"})
        call(alice, "web", "POST", "/v1/holds", "/v1/holds",
             json={"category_id": "cat-jazz-std", "seats": 1})
        call(alice, "web", "POST", "/v1/holds", "/v1/holds",
             headers={"Idempotency-Key": uuid.uuid4().hex},
             json={"category_id": "cat-jazz-std", "seats": 1, "seat_ids": None}, expected=422)
        call(alice, "payments", "POST", "/v1/holds/{id}/payments", f"/v1/holds/{hold_id}/payments",
             headers={"Idempotency-Key": uuid.uuid4().hex})
        operation = call(alice, "payments", "POST", "/v1/holds/{id}/payments",
                         f"/v1/holds/{hold_id}/payments", headers={"Idempotency-Key": key + "payment"})
        if operation.status_code == 202:
            call(alice, "payments", "GET", "/v1/operations/{op}",
                 f"/v1/operations/{operation.json()['id']}")
        call(alice, "web", "POST", "/v1/categories/{id}/close-sales",
             "/v1/categories/no-such-category/close-sales")
        call(staff, "web", "POST", "/v1/categories/{id}/close-sales",
             "/v1/categories/no-such-category/close-sales")
        call(staff, "web", "POST", "/v1/categories/{id}/open-sales",
             "/v1/categories/no-such-category/open-sales")
        call(alice, "web", "POST", "/v1/staff/tickets/{ticket_id}/return",
             "/v1/staff/tickets/tkt-demo-1/return")
        call(staff, "web", "GET", "/v1/staff/waitlist/reserves/{reserve_id}",
             "/v1/staff/waitlist/reserves/no-such-reserve", expected=404)
        call(staff, "web", "POST", "/v1/staff/waitlist/reserves/{reserve_id}/fulfill",
             "/v1/staff/waitlist/reserves/no-such-reserve/fulfill")

        for path in ("/health", "/metrics", "/metrics/prom", "/v1/coordinator",
                     "/v1/history", "/v1/reports/main", "/v1/reports/main/reference",
                     "/v1/reports/main/published", "/v1/panel", "/v1/panel/batch"):
            expected = (200, 503) if path == "/v1/reports/main" else \
                       (200, 404) if path in ("/v1/reports/main/published", "/v1/reports/main/reference", "/v1/panel/batch") else 200
            call(dpc, "dpc", "GET", path, path, headers=auth if path.startswith("/v1/") else None,
                 expected=expected)
        call(dpc, "dpc", "GET", "/v1/sector/{sector_id}", "/v1/sector/e2e-sector-jazz", headers=auth)
        call(dpc, "dpc", "GET", "/v1/scans/{scan_id}", "/v1/scans/no-such-scan", headers=auth, expected=404)
        call(dpc, "dpc", "POST", "/v1/scans", "/v1/scans", headers=auth,
             json={"scan_id": "contract-" + uuid.uuid4().hex, "ticket_id": "tkt-demo-1",
                   "gate": "gate-1", "sector_id": "no-such-sector",
                   "event_time": "2035-06-01T16:30:00Z"}, expected=404)
        call(dpc, "dpc", "GET", "/v1/coordinator", "/v1/coordinator", expected=401)
        call(dpc, "dpc", "POST", "/v1/compute", "/v1/compute", headers=auth,
             json={"a": 0, "b": 90, "n": 10000, "workers": 2, "method": "simpson", "order": 4})
        call(dpc, "dpc", "POST", "/v1/compute", "/v1/compute", headers=auth,
             json={"a": 0, "b": 90, "n": "10000", "workers": 2, "method": "simpson", "order": 4}, expected=400)
        scan_id = "contract-" + uuid.uuid4().hex
        scan = call(dpc, "dpc", "POST", "/v1/scans", "/v1/scans", headers=auth, json={
            "scan_id": scan_id, "ticket_id": "tkt-demo-1", "gate": "gate-1",
            "sector_id": "e2e-sector-jazz", "event_time": "2035-06-01T16:30:00Z"})
        assert scan.status_code == 202, scan.text
        call(dpc, "dpc", "POST", "/v1/scans", "/v1/scans", headers=auth, json={
            "scan_id": scan_id, "ticket_id": "tkt-demo-1", "gate": "gate-1",
            "sector_id": "e2e-sector-jazz", "event_time": "2035-06-01T16:30:00Z"}, expected=202)
        call(dpc, "dpc", "POST", "/v1/scans", "/v1/scans", headers=auth, json={
            "scan_id": scan_id, "ticket_id": "tkt-demo-1", "gate": "another-gate",
            "sector_id": "e2e-sector-jazz", "event_time": "2035-06-01T16:30:00Z"}, expected=409)
        call(dpc, "dpc", "POST", "/v1/scans", "/v1/scans", headers=auth,
             json={"scan_id": "contract-" + uuid.uuid4().hex, "ticket_id": "tkt-demo-1",
                   "gate": "gate-1", "sector_id": "e2e-sector-jazz", "event_time": 1234567890}, expected=400)
        call(dpc, "dpc", "POST", "/v1/scans", "/v1/scans", headers=auth,
             json={"scan_id": "contract-" + uuid.uuid4().hex, "ticket_id": "tkt-demo-1",
                   "gate": "gate-1", "sector_id": "e2e-sector-jazz", "event_time": "1234567890"}, expected=400)
        call(dpc, "dpc", "GET", "/v1/scans/{scan_id}", f"/v1/scans/{scan_id}", headers=auth)
        waitlist_body = {"waitlist_id": "contract-" + uuid.uuid4().hex,
                         "performance_id": "scr-jazz-1", "buyer_id": "usr-alice"}
        # A previous run may already have queued this buyer for the performance.
        call(dpc, "dpc", "POST", "/v1/waitlist", "/v1/waitlist", headers=auth, json=waitlist_body, expected=(201, 409))
        call(dpc, "dpc", "POST", "/v1/waitlist", "/v1/waitlist", headers=auth, json=waitlist_body, expected=409)
        call(dpc, "dpc", "POST", "/v1/waitlist", "/v1/waitlist", headers=auth,
             json={**waitlist_body, "waitlist_id": "contract-" + uuid.uuid4().hex,
                   "performance_id": "no-such-performance"}, expected=404)
        call(dpc, "dpc", "POST", "/v1/waitlist", "/v1/waitlist", headers=auth,
             json={**waitlist_body, "waitlist_id": "contract-" + uuid.uuid4().hex,
                   "buyer_id": "no-such-buyer"}, expected=404)
        report = call(dpc, "dpc", "POST", "/v1/reports/main/refresh",
                      "/v1/reports/main/refresh", headers=auth)
        assert report.status_code in (202, 409, 503), report.text
        if report.status_code == 202:
            assert report.headers.get("location") == "/v1/reports/main"
        call(alice, "web", "POST", "/v1/auth/logout", "/v1/auth/logout", expected=204)
    print(f"PASS {len(checked)} HTTP responses checked against OpenAPI")
    if undocumented_bodies:
        print("Responses with an undocumented body:", *undocumented_bodies, sep="\n  ")
        raise AssertionError(f"{len(undocumented_bodies)} response bodies are missing from OpenAPI")


if __name__ == "__main__":
    main()
