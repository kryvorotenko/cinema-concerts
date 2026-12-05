"""Compare finalized C01 stream windows with the independent batch endpoint."""

import os
import time

import httpx

BASE = os.environ.get("DPC_BASE", "http://127.0.0.1:8000")
HEADERS = {"Authorization": "Bearer " + os.environ.get("API_TOKEN", "dev-token")}


def windows(client: httpx.Client, path: str) -> list[dict]:
    response = client.get(path, headers=HEADERS)
    response.raise_for_status()
    return response.json()["windows"]


with httpx.Client(base_url=BASE, timeout=10, trust_env=False) as client:
    expected = windows(client, "/v1/panel/batch")
    assert expected, "batch reference is empty"
    deadline = time.monotonic() + 180
    keys = {(row["gate"], row["window_start"], row["window_end"]) for row in expected}
    while True:
        actual = [row for row in windows(client, "/v1/panel")
                  if (row["gate"], row["window_start"], row["window_end"]) in keys]
        if actual == expected:
            break
        if time.monotonic() >= deadline:
            raise AssertionError(f"stream {actual!r} differs from batch {expected!r}")
        time.sleep(2)
    print(f"DPC Lab 5: {len(actual)} finalized windows match the independent batch")
