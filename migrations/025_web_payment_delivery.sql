ALTER TABLE outbox ADD COLUMN trace_context jsonb;

CREATE TABLE payment_delivery (
    delivery_id text PRIMARY KEY,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    retry_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    quarantined_at timestamptz,
    reason text,
    topic text NOT NULL,
    message_key bytea,
    message_value bytea,
    headers jsonb NOT NULL
);
