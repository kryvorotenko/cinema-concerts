"""Atomic publication of a completed Spark report."""

import json
import os
import re
import uuid
from pathlib import Path


RUN_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}")


def publish(output_dir: str | Path) -> Path:
    directory = Path(output_dir)

    if RUN_ID.fullmatch(directory.name) is None:
        raise ValueError("Invalid report run ID")

    if not (directory / "_SUCCESS").is_file():
        raise RuntimeError("Report is not complete")

    parts = sorted(directory.glob("part-*.json"))
    if not parts:
        raise RuntimeError("Report has no output files")

    for part in parts:
        with part.open(encoding="utf-8") as source:
            for line in source:
                if line.strip():
                    json.loads(line)

    pointer = directory.parent / "current.json"
    temporary = directory.parent / f".current-{uuid.uuid4().hex}.tmp"

    try:
        with temporary.open("w", encoding="utf-8") as target:
            json.dump({"run": directory.name}, target)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())

        os.replace(temporary, pointer)
    finally:
        temporary.unlink(missing_ok=True)

    return pointer