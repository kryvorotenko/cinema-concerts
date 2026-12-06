"""Prepare the same small C01 input for Spark streaming and the batch endpoint.

Run from the repository root after starting the shared Compose stack with the
spark profile. This is intended for a fresh test volume.
"""

import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]
DESTINATION = "/data/c01-lab5/events-duplicates.jsonl"


def run(*args: str, input_text: str | None = None) -> None:
    result = subprocess.run(
        ["docker", "compose", *args], cwd=ROOT, input=input_text,
        text=True, capture_output=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"docker compose {' '.join(args)}: {result.stderr.strip()}")


def fixture() -> list[dict]:
    base = datetime(2045, 1, 1, 17, tzinfo=timezone.utc)
    rows = []
    for event_id, seconds, gate, accepted in (
        ("panel-c01-1", 10, "panel-gate-a", True),
        ("panel-c01-2", 40, "panel-gate-a", True),
        ("panel-c01-3", 65, "panel-gate-b", True),
        ("panel-c01-4", 75, "panel-gate-b", False),
    ):
        rows.append({
            "event_id": event_id, "event_time": (base + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z"),
            "scan_id": event_id, "gate": gate, "accepted": accepted, "kind": "scan",
        })
    rows.append(dict(rows[0]))  # A repeated delivery must not increase the count.
    rows.append({
        "event_id": "panel-c01-tick", "event_time": (base + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "scan_id": "panel-c01-tick", "gate": "panel-control", "accepted": False, "kind": "watermark_tick",
    })
    return rows


def main() -> None:
    rows = fixture()
    with tempfile.TemporaryDirectory() as temporary:
        source = Path(temporary) / "events-duplicates.jsonl"
        source.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")
        run("exec", "-T", "api", "mkdir", "-p", "/data/c01-lab5")
        run("cp", str(source), f"api:{DESTINATION}")

    messages = "".join("panel-c01|" + json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    run("exec", "-T", "broker", "/opt/kafka/bin/kafka-console-producer.sh",
        "--bootstrap-server", "broker:9092", "--topic", "ticket-telemetry",
        "--property", "parse.key=true", "--property", "key.separator=|", input_text=messages)

    base = os.environ.get("DPC_BASE", "http://127.0.0.1:8000")
    token = os.environ.get("API_TOKEN", "dev-token")
    with httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=10) as client:
        reference = client.get("/v1/panel/batch")
        reference.raise_for_status()
        expected = [row for row in reference.json()["windows"] if row["gate"].startswith("panel-gate-")]
        assert len(expected) == 2, expected
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            current = client.get("/v1/panel")
            current.raise_for_status()
            actual = [row for row in current.json()["windows"] if row["gate"].startswith("panel-gate-")]
            if actual == expected:
                print(f"PASS panel prepared: {len(actual)} windows, {sum(row['pass_count'] for row in actual)} admissions")
                return
            time.sleep(2)
    raise TimeoutError("The Spark stream did not finalize the prepared panel windows")


if __name__ == "__main__":
    main()
