"""Compare a fault-run stream's persisted windows with its exact JSONL input."""

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("events", type=Path)
parser.add_argument("gate_prefix")
args = parser.parse_args()

seen = set()
expected = Counter()
for line in args.events.read_text(encoding="utf-8-sig").splitlines():
    event = json.loads(line)
    if event["event_id"] in seen:
        continue
    seen.add(event["event_id"])
    if event.get("kind") == "scan" and event.get("accepted") is True:
        minute = event["event_time"][:16].replace("T", " ")
        expected[(event["gate"], minute)] += 1

query = (
    "SELECT gate,to_char(window_start,'YYYY-MM-DD HH24:MI'),pass_count "
    "FROM dpc_stream_windows WHERE gate LIKE '" + args.gate_prefix + "-%' ORDER BY 1,2"
)
result = subprocess.run(
    ["docker", "compose", "exec", "-T", "postgres", "psql", "-XqAt", "-F", "|", "-U", "app", "-d", "app", "-c", query],
    capture_output=True, text=True, check=True,
)
actual = {}
for line in result.stdout.splitlines():
    gate, minute, count = line.split("|")
    actual[(gate, minute)] = int(count)

assert actual == expected, f"stream={actual!r}\nreference={dict(expected)!r}"
print(f"DPC O5.4: {len(actual)} windows, {sum(actual.values())} accepted events; exact match")
