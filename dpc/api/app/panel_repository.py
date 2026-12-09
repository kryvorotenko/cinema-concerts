"""Read finalized windows and the independent batch input."""

import json
from pathlib import Path
from typing import Iterator

from . import db

BATCH_FILE = Path("/data/c01-lab5/events-duplicates.jsonl")


async def finalized_windows() -> list[dict]:
    async with db.connection() as conn:
        result = await conn.execute("""
            SELECT gate, window_start, window_end, pass_count
            FROM dpc_stream_windows
            ORDER BY window_start, gate
        """)
        return await result.fetchall()


def batch_events() -> Iterator[dict]:
    with BATCH_FILE.open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)
