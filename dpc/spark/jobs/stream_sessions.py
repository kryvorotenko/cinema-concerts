"""D5.2: custom event-time sessions with Spark GroupState."""

import os
from datetime import datetime, timezone

import pandas as pd
import psycopg
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.streaming.state import GroupStateTimeout

from session_logic import GAP_MS, add_event, finish_session
from stream import SCHEMA


def output_row(gate, session):
    start, end, count = session
    return {
        "gate": str(gate),
        "session_start_ms": int(start),
        "session_end_ms": int(end),
        "pass_count": int(count),
    }


def update_sessions(key, batches, state):
    """Maintain one active session per gate."""
    gate = str(key[0])

    if state.hasTimedOut:
        if state.exists:
            completed = finish_session(state.get)
            state.remove()
            yield pd.DataFrame([output_row(gate, completed)])
        return

    timestamps = []

    for batch in batches:
        for value in batch["event_time"].dropna():
            timestamp_ms = int(
                pd.Timestamp(value).value // 1_000_000
            )
            timestamps.append(timestamp_ms)

    if not timestamps:
        return

    current = state.get if state.exists else None
    completed_rows = []

    for timestamp_ms in sorted(timestamps):
        if current is not None and timestamp_ms < current[1]:
            raise ValueError(
                "Out-of-order event across microbatches"
            )

        current, completed = add_event(current, timestamp_ms)

        if completed is not None:
            completed_rows.append(output_row(gate, completed))

    state.update(tuple(int(x) for x in current))
    state.setTimeoutTimestamp(int(current[1] + GAP_MS))

    if completed_rows:
        yield pd.DataFrame(completed_rows)


def write_sessions(batch, batch_id):
    rows = batch.collect()

    if not rows:
        print(f"session batch {batch_id}: empty", flush=True)
        return

    def utc(milliseconds):
        return datetime.fromtimestamp(
            milliseconds / 1000, timezone.utc
        )

    values = [
        (
            row["gate"],
            utc(row["session_start_ms"]),
            utc(row["session_end_ms"]),
            row["pass_count"],
        )
        for row in rows
    ]

    sql = """
        INSERT INTO dpc_stream_sessions (
            gate, session_start, session_end, pass_count
        )
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (gate, session_start, session_end)
        DO UPDATE SET pass_count = EXCLUDED.pass_count
    """

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cursor:
            cursor.executemany(sql, values)

    print(
        f"session batch {batch_id}: saved {len(rows)} sessions",
        flush=True,
    )


def main():
    spark = (
        SparkSession.builder
        .appName("c01-d52-custom-sessions")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )

    events = (
        spark.readStream.format("kafka")
        .option(
            "kafka.bootstrap.servers",
            os.environ.get("KAFKA_BOOTSTRAP", "broker:9092"),
        )
        .option("subscribe", os.environ["EVENTS_TOPIC"])
        .option("startingOffsets", "earliest")
        .load()
        .select(
            F.from_json(
                F.col("value").cast("string"), SCHEMA
            ).alias("event")
        )
        .select("event.*")
        .withColumn("event_time", F.to_timestamp("event_time"))
    )

    prepared = (
        events.filter(
            F.col("event_id").isNotNull()
            & F.col("event_time").isNotNull()
        )
        .withWatermark("event_time", "5 minutes")
        .dropDuplicatesWithinWatermark(["event_id"])
    )

    accepted = prepared.filter(
        (F.col("kind") == "scan")
        & (F.col("accepted") == True)
        & F.col("gate").isNotNull()
        & (F.trim("gate") != "")
    )

    sessions = accepted.groupBy("gate").applyInPandasWithState(
        update_sessions,
        outputStructType=(
            "gate string, session_start_ms long, "
            "session_end_ms long, pass_count long"
        ),
        stateStructType=(
            "first_ms long, last_ms long, pass_count long"
        ),
        outputMode="Append",
        timeoutConf=GroupStateTimeout.EventTimeTimeout,
    )

    query = (
        sessions.writeStream
        .outputMode("append")
        .option(
            "checkpointLocation",
            os.environ["STREAM_CHECKPOINT"],
        )
        .foreachBatch(write_sessions)
        .start()
    )

    query.awaitTermination()


if __name__ == "__main__":
    main()