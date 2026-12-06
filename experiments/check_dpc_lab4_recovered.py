"""Compare a worker-failure Spark report with the independent Parquet reference."""

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
expected = json.loads((root / "reference.json").read_text(encoding="utf-8"))["rows"]
actual = []
for part in sorted((root / "o45-recovered-report").glob("part-*.json")):
    actual.extend(json.loads(line) for line in part.read_text(encoding="utf-8").splitlines() if line.strip())

key = lambda row: (row["performance_id"], row["gate"])
assert len(actual) == len({key(row) for row in actual}), "duplicate report group"
assert sorted(actual, key=key) == sorted(expected, key=key), "recovered report differs from independent reference"
print(f"DPC O4.5: recovered report has {len(actual)} exact groups and {sum(r['pass_count'] for r in actual)} accepted scans")
