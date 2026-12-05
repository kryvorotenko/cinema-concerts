"""Live Web ticket -> DPC admission -> outbox -> Kafka -> Spark panel check."""

import json
import subprocess
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx

run = uuid4().hex[:8]
gate = f"e2e-live-{run}"
scan_id = f"e2e-live-scan-{run}"
ticket_id = "dpc-test-ticket-20"


def sql(statement: str) -> str:
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "app", "-d", "app"],
        input=statement, text=True, capture_output=True, check=True,
    )
    return result.stdout.strip()


sql(f"DELETE FROM processed_effects WHERE handler='admission' AND effect_key='{ticket_id}'; "
    "UPDATE sectors SET inside=0 WHERE id='dpc-test-sector';")
latest = sql("SELECT coalesce(max(window_end), now()) FROM dpc_stream_windows;")
if latest.endswith("+00"):
    latest += ":00"
event_moment = max(datetime.now(timezone.utc), datetime.fromisoformat(latest)) + timedelta(hours=1)
event_time = event_moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")

with httpx.Client(base_url="http://127.0.0.1:8000", timeout=10, trust_env=False,
                  headers={"Authorization": "Bearer dev-token"}) as client:
    reply = client.post("/v1/scans", json={
        "scan_id": scan_id, "ticket_id": ticket_id, "gate": gate,
        "sector_id": "dpc-test-sector", "event_time": event_time,
    })
    assert reply.status_code == 202, reply.text

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        row = client.get(f"/v1/scans/{scan_id}").json()
        if row["state"] in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    assert row["state"] == "done" and row["decision"]["accepted"], row

    outbox_id = f"admission:{scan_id}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        published = sql(f"SELECT published_at IS NOT NULL FROM outbox WHERE id='{outbox_id}';")
        if published == "t":
            break
        time.sleep(0.5)
    assert published == "t", "admission event was not published"
    outbox_count = int(sql(f"SELECT count(*) FROM outbox WHERE event_type='admission.decided' "
                           f"AND payload->>'ticket_id'='{ticket_id}';"))
    replay = client.post("/v1/scans", json={
        "scan_id": f"{scan_id}-repeat", "ticket_id": ticket_id, "gate": gate,
        "sector_id": "dpc-test-sector", "event_time": event_time,
    })
    assert replay.status_code == 202, replay.text
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        replay_row = client.get(f"/v1/scans/{scan_id}-repeat").json()
        if replay_row["state"] in ("done", "rejected", "failed"):
            break
        time.sleep(0.2)
    assert replay_row["decision"] == row["decision"], replay_row
    assert int(sql(f"SELECT count(*) FROM outbox WHERE event_type='admission.decided' "
                   f"AND payload->>'ticket_id'='{ticket_id}';")) == outbox_count

    tick_time = (event_moment + timedelta(minutes=20)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    tick = json.dumps({"event_id": f"tick-{run}", "event_time": tick_time,
                       "scan_id": f"tick-{run}", "gate": "control", "accepted": False,
                       "kind": "watermark_tick"}) + "\n"
    subprocess.run(["docker", "compose", "exec", "-T", "broker",
                    "/opt/kafka/bin/kafka-console-producer.sh", "--bootstrap-server", "broker:9092",
                    "--topic", "ticket-telemetry"], input=tick, text=True, check=True)

    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        panel = client.get("/v1/panel").json()["windows"]
        matched = [window for window in panel if window["gate"] == gate]
        if matched:
            break
        time.sleep(2)
    assert len(matched) == 1 and matched[0]["pass_count"] == 1, matched
    print(f"Live admission -> outbox -> Kafka -> Spark -> panel: {gate}, count=1; replay did not publish twice")
