"""Read the atomically published Spark report and its reference."""

import json
import os
import re
from pathlib import Path

from .problems import Problem

DATA_DIR = Path(os.environ.get("DPC_REPORT_DATA_DIR", "/data/c01-lab4"))
REPORTS_DIR = DATA_DIR / "reports"
REFERENCE_FILE = DATA_DIR / "reference.json"
RUN_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")


def read_published_report() -> dict | None:
    """Read only the report selected by the atomic pointer."""
    pointer_path = REPORTS_DIR / "current.json"
    try:
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise Problem(500, "report-pointer-unreadable", "Published report pointer cannot be read") from exc

    run = pointer.get("run") if isinstance(pointer, dict) else None
    if not isinstance(run, str) or RUN_ID.fullmatch(run) is None:
        raise Problem(500, "report-pointer-invalid", "Published report pointer is invalid")

    directory = REPORTS_DIR / run
    try:
        if not (directory / "_SUCCESS").is_file():
            raise FileNotFoundError(directory)
        parts = sorted(directory.glob("part-*.json"))
        if not parts:
            raise FileNotFoundError(directory)
        rows = []
        for path in parts:
            with path.open(encoding="utf-8") as part:
                rows.extend(json.loads(line) for line in part if line.strip())
    except (OSError, ValueError) as exc:
        raise Problem(500, "report-result-unreadable", "Published report cannot be read") from exc
    return {"run": run, "rows": rows}


def read_reference() -> dict:
    try:
        return json.loads(REFERENCE_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise Problem(404, "report-reference-missing", "Prepare the independent Parquet reference first") from exc
    except (OSError, ValueError) as exc:
        raise Problem(500, "report-reference-unreadable", "Report reference cannot be read") from exc
