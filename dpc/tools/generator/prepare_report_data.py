"""Create the reproducible DPC LR4 Parquet input once in the shared data volume."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


ROOT = Path(os.environ.get("DPC_REPORT_DATA_DIR", "/data/c01-lab4"))
GENERATOR = Path("/generator/generate_history.py")
SPEC = Path("/generator/spec.c01.large.json")
REFERENCE_JOB = Path("/jobs/report_reference.py")


def main() -> None:
    scans = ROOT / "scans"
    performances = ROOT / "performances" / "performances.parquet"
    reference = ROOT / "reference.json"
    if scans.is_dir() and any(scans.glob("part-*.parquet")) and performances.is_file() and reference.is_file():
        print(f"DPC report data already prepared in {ROOT}; keeping existing Parquet files")
        return

    ROOT.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, str(GENERATOR), str(SPEC), "--out", str(ROOT)],
        check=True,
    )

    temporary = ROOT / f".reference-{uuid4().hex}.tmp"
    try:
        subprocess.run(
            [sys.executable, str(REFERENCE_JOB), str(ROOT), "--out", str(temporary)],
            check=True,
        )
        os.replace(temporary, reference)
    finally:
        temporary.unlink(missing_ok=True)

    print(f"DPC report data and independent reference are ready in {ROOT}")


if __name__ == "__main__":
    main()
