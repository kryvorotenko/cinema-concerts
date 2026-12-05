"""Reproducible D5.2 session and timeout scenario."""

import json
from pathlib import Path

ROOT = Path("data/c01-lab5")
ROOT.mkdir(parents=True, exist_ok=True)


def scan(event_id, gate, clock, accepted=True):
    return {
        "event_id": event_id,
        "event_time": f"2026-10-18T{clock}.000Z",
        "scan_id": event_id,
        "gate": gate,
        "accepted": accepted,
        "kind": "scan",
        "kafka_key": "c01-d52",
    }


events = [
    scan("d52-a1", "gate-a", "17:00:10"),
    scan("d52-b1", "gate-b", "17:00:25"),
    scan("d52-a2", "gate-a", "17:01:00"),
    scan("d52-b2", "gate-b", "17:01:10"),
    scan("d52-a3", "gate-a", "17:01:40"),
    scan("d52-b3", "gate-b", "17:06:00"),
    scan("d52-a4", "gate-a", "17:07:00"),
    scan("d52-a5", "gate-a", "17:07:30"),
    scan("d52-rejected", "gate-b", "17:07:40", False),
]

events.append(dict(events[2]))

tick = {
    "event_id": "d52-tick",
    "event_time": "2026-10-18T17:30:00.000Z",
    "scan_id": "tick",
    "gate": "control",
    "accepted": False,
    "kind": "watermark_tick",
    "kafka_key": "c01-d52",
}


def write(name, rows):
    path = ROOT / name
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )
    return path


write("d52-events.jsonl", events)
write("d52-tick.jsonl", [tick])

print("D5.2 DATA READY")
print("EVENT MESSAGES:", len(events))
print("CONTROL MESSAGES: 1")
print("EXPECTED SESSIONS: 4")
print("EXPECTED ACCEPTED: 8")