"""Panel aggregation rules shared with the Spark stream contract."""

from collections import Counter
from datetime import datetime, timedelta, timezone

from . import panel_repository
from .problems import Problem


async def finalized_windows() -> dict:
    return {"windows": await panel_repository.finalized_windows()}


def batch_windows() -> dict:
    seen = set()
    counts = Counter()
    try:
        for event in panel_repository.batch_events():
            if event.get("kind") != "scan":
                continue
            event_id = event.get("event_id")
            if not isinstance(event_id, str) or not event_id.strip() or event_id in seen:
                continue
            seen.add(event_id)
            if event.get("accepted") is not True:
                continue
            gate = event.get("gate")
            if not isinstance(gate, str) or not gate.strip():
                continue
            timestamp = datetime.fromisoformat(event["event_time"].replace("Z", "+00:00"))
            minute = timestamp.astimezone(timezone.utc).replace(second=0, microsecond=0)
            counts[(minute, gate)] += 1
    except FileNotFoundError as exc:
        raise Problem(404, "batch-input-missing", "Batch input file is missing") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise Problem(500, "batch-input-invalid", "Batch input is invalid") from exc
    windows = [{"gate": gate, "window_start": minute,
                "window_end": minute + timedelta(minutes=1), "pass_count": count}
               for (minute, gate), count in sorted(counts.items())]
    return {"windows": windows}
