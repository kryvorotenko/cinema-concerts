
"""Streaming and independent batch panel for DPC Lab 5."""

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends

from . import db
from .auth import require_token
from .problems import Problem


BATCH_FILE = Path("/data/c01-lab5/events-duplicates.jsonl")

router = APIRouter(
    prefix="/v1/panel",
    dependencies=[Depends(require_token)],
)


@router.get("")
async def get_panel() -> dict:
    """Read finalized streaming windows from PostgreSQL."""
    async with db.connection() as conn:
        result = await conn.execute(
            """
            SELECT gate, window_start, window_end, pass_count
            FROM dpc_stream_windows
            ORDER BY window_start, gate
            """
        )
        rows = await result.fetchall()

    return {"windows": rows}


@router.get("/batch")
def get_panel_batch() -> dict:
    """Calculate the same one-minute windows without Spark."""
    seen = set()
    counts = Counter()

    try:
        with BATCH_FILE.open(encoding="utf-8") as source:
            for line in source:
                if not line.strip():
                    continue

                event = json.loads(line)

                if event.get("kind") != "scan":
                    continue

                event_id = event.get("event_id")
                if not isinstance(event_id, str) or not event_id.strip():
                    continue

                if event_id in seen:
                    continue
                seen.add(event_id)

                if event.get("accepted") is not True:
                    continue

                gate = event.get("gate")
                if not isinstance(gate, str) or not gate.strip():
                    continue

                timestamp = datetime.fromisoformat(
                    event["event_time"].replace("Z", "+00:00")
                )
                minute = (
                    timestamp.astimezone(timezone.utc)
                    .replace(second=0, microsecond=0)
                )
                counts[(minute, gate)] += 1

    except FileNotFoundError as exc:
        raise Problem(
            404, "batch-input-missing", "Batch input file is missing"
        ) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise Problem(
            500, "batch-input-invalid", "Batch input is invalid"
        ) from exc

    windows = [
        {
            "gate": gate,
            "window_start": minute,
            "window_end": minute + timedelta(minutes=1),
            "pass_count": count,
        }
        for (minute, gate), count in sorted(counts.items())
    ]

    return {"windows": windows}
