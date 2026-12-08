"""Run the actual checks.yaml scenario twice against a fresh or existing stack."""

import os
import time
from contextlib import ExitStack
from pathlib import Path

import httpx
import yaml


ROOT = Path(__file__).resolve().parents[1]


def matches(response: httpx.Response, step: dict) -> bool:
    if response.status_code != step["status"]:
        return False
    expected = step.get("expect", {})
    if not expected:
        return True
    try:
        body = response.json()
    except ValueError:
        return False
    return all(body.get(key) == value for key, value in expected.items())


def main() -> None:
    checks = yaml.safe_load((ROOT / "checks.yaml").read_text(encoding="utf-8"))
    scenario = checks["scenario"]
    web_base = os.getenv("WEB_BASE", checks["web"]["base"])
    dpc_base = os.getenv("DPC_BASE", checks["dpc"]["base"])
    token = os.getenv("API_TOKEN", "dev-token")
    dpc_headers = {"Authorization": f"Bearer {token}"}
    scan_step = next(step for step in scenario if step["part"] == "dpc" and step["method"] == "POST")
    scan_id = scan_step["body"]["scan_id"]

    with ExitStack() as stack:
        anonymous_web = stack.enter_context(httpx.Client(base_url=web_base, timeout=10, trust_env=False))
        dpc = stack.enter_context(httpx.Client(base_url=dpc_base, timeout=10, trust_env=False))
        web_users = {}
        for alias, credentials in checks["web"]["users"].items():
            client = stack.enter_context(httpx.Client(base_url=web_base, timeout=10, trust_env=False))
            login = client.post("/v1/auth/login", json=credentials)
            assert login.status_code == 200 and "session=" in login.headers.get("set-cookie", ""), login.text
            web_users[alias] = client

        resource_path = checks["dpc"]["resource"]["path"]
        initial_response = dpc.get(resource_path, headers=dpc_headers)
        assert initial_response.status_code == 200, initial_response.text
        initial = initial_response.json()["inside"]
        prior_scan = dpc.get(f"/v1/scans/{scan_id}", headers=dpc_headers)
        assert prior_scan.status_code in (200, 404), prior_scan.text
        expected_inside = initial if prior_scan.status_code == 200 else None

        for attempt in (1, 2):
            for step in scenario:
                client = dpc if step["part"] == "dpc" else web_users.get(step.get("user"), anonymous_web)
                headers = dpc_headers if step["part"] == "dpc" else None
                response = client.request(step["method"], step["path"], headers=headers, json=step.get("body"))
                deadline = time.monotonic() + step.get("wait", 0)
                while not matches(response, step) and time.monotonic() < deadline:
                    time.sleep(0.1)
                    response = client.request(step["method"], step["path"], headers=headers)
                assert matches(response, step), (step["name"], response.status_code, response.text)

            decision = dpc.get(f"/v1/scans/{scan_id}", headers=dpc_headers)
            assert decision.status_code == 200 and decision.json()["decision"]["accepted"], decision.text
            resource = dpc.get(resource_path, headers=dpc_headers)
            assert resource.status_code == 200 and resource.json()[checks["dpc"]["resource"]["ok_field"]], resource.text
            if expected_inside is None:
                # Another scan may already have consumed this ticket in the same sector.
                assert resource.json()["inside"] in (initial, initial + 1), resource.text
                expected_inside = resource.json()["inside"]
            assert resource.json()["inside"] == expected_inside, resource.text
            print(f"PASS scenario run {attempt}: scan={decision.json()['state']}, inside={resource.json()['inside']}")


if __name__ == "__main__":
    main()
