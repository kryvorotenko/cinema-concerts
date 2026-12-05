-- D5.2: completed custom event-time sessions.

CREATE TABLE dpc_stream_sessions (
    gate text NOT NULL,
    session_start timestamptz NOT NULL,
    session_end timestamptz NOT NULL,
    pass_count bigint NOT NULL CHECK (pass_count > 0),

    PRIMARY KEY (gate, session_start, session_end),
    CHECK (session_end > session_start)
);