"""Streaming job (lab 5) - skeleton: Kafka source, JSON schema, checkpoint, an empty foreachBatch.

Runs as the service stream of compose.yaml; restart keeps the checkpoint in /data (O5.4):
    docker compose kill stream && docker compose up -d stream
Yours: the event schema of your card, event-time windows and watermark (WATERMARK_MINUTES),
deduplication (O5.1) and an idempotent write of finalized results in write_batch (O5.4).
"""

import os

import psycopg
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import BooleanType, StringType, StructField, StructType

CHECKPOINT = os.environ.get(
    "STREAM_CHECKPOINT",
    "/data/checkpoints/c01-lab5"
)

# TODO (O5.1): the fields of your event; event_time in UTC (ISO 8601 with Z or epoch milliseconds)
SCHEMA = StructType(
    [
        StructField("event_id", StringType()),
        StructField("event_time", StringType()),
        StructField("scan_id", StringType()),
        StructField("gate", StringType()),
        StructField("accepted", BooleanType()),
        StructField("kind", StringType()),
    ]
)


def write_batch(batch: DataFrame, batch_id: int) -> None:
    rows = batch.collect()

    if not rows:
        print(f"batch {batch_id}: no finalized windows")
        return

    duration = os.environ.get("WINDOW_DURATION", "1 minute")
    slide = os.environ.get("WINDOW_SLIDE", duration)

    profiles = {
        ("1 minute", "1 minute"): "dpc_stream_windows",
        ("2 minutes", "1 minute"): "dpc_stream_windows_sliding",
    }

    table = profiles.get((duration, slide))
    if table is None:
        raise ValueError("Unsupported window profile")

    sql = f"""
        INSERT INTO {table} (
            gate, window_start, window_end, pass_count
        )
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (gate, window_start, window_end)
        DO UPDATE SET pass_count = EXCLUDED.pass_count
    """

    values = [
        (
            row["gate"],
            row["window_start"],
            row["window_end"],
            row["pass_count"],
        )
        for row in rows
    ]

    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cursor:
            cursor.executemany(sql, values)

    # O5.4: simulate a driver crash after PostgreSQL commit,
    # but before Spark checkpoints this microbatch.
    if os.environ.get("DPC_O54_CRASH_AFTER_COMMIT") == "1":
        from pathlib import Path

        marker = Path(
            os.environ.get(
                "DPC_O54_MARKER",
                "/data/o54-fault-injected.marker",
            )
        )
        marker.parent.mkdir(parents=True, exist_ok=True)

        try:
            with marker.open("x", encoding="utf-8") as file:
                file.write(f"{batch_id}\n")
                file.flush()
                os.fsync(file.fileno())
        except FileExistsError:
            pass
        else:
            print(
                f"O5.4 FAULT AFTER COMMIT: batch={batch_id}",
                flush=True,
            )
            os._exit(71)
    print(f"batch {batch_id}: saved {len(rows)} finalized windows")


def main() -> None:
    spark = (
    SparkSession.builder
    .appName("stream")
    .config("spark.sql.session.timeZone", "UTC")
    .getOrCreate()
)

    events = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", os.environ.get("KAFKA_BOOTSTRAP", "kafka:9092"))
        .option("subscribe", os.environ.get("EVENTS_TOPIC", "ticket-telemetry"))
        .option("startingOffsets", "earliest")
        .load()
        .select(F.from_json(F.col("value").cast("string"), SCHEMA).alias("e"))
        .select("e.*")
        .withColumn("event_time", F.to_timestamp("event_time"))
    )


    watermark_minutes = int(os.environ.get("WATERMARK_MINUTES", "5"))

    if watermark_minutes <= 0:
        raise ValueError("WATERMARK_MINUTES must be positive")

    deduplicated = (
        events.filter(
            F.col("event_id").isNotNull()
            & (F.trim(F.col("event_id")) != "")
            & F.col("event_time").isNotNull()
        )
        .withWatermark("event_time", f"{watermark_minutes} minutes")
        .dropDuplicatesWithinWatermark(["event_id"])
    )


    window_duration = os.environ.get("WINDOW_DURATION", "1 minute")
    window_slide = os.environ.get("WINDOW_SLIDE", window_duration)

    windowed = (
        deduplicated.filter(
            (F.col("kind") == "scan")
            & (F.col("accepted") == True)
            & F.col("gate").isNotNull()
            & (F.trim(F.col("gate")) != "")
        )
        .groupBy(
            F.window("event_time", window_duration, window_slide).alias("window"),
            F.col("gate"),
        )
        .count()
        .select(
            F.col("gate"),
            F.col("window.start").alias("window_start"),
            F.col("window.end").alias("window_end"),
            F.col("count").alias("pass_count"),
        )
    )


    query = (
        windowed.writeStream.outputMode("append")
        .option("checkpointLocation", CHECKPOINT)
        .foreachBatch(write_batch)
        .start()
    )
    query.awaitTermination()


if __name__ == "__main__":
    main()
