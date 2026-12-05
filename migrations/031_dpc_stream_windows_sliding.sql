-- D5.1: isolated results for 2-minute sliding windows.

CREATE TABLE dpc_stream_windows_sliding (
    gate text NOT NULL,
    window_start timestamptz NOT NULL,
    window_end timestamptz NOT NULL,
    pass_count bigint NOT NULL CHECK (pass_count >= 0),

    PRIMARY KEY (gate, window_start, window_end),
    CHECK (window_end = window_start + interval '2 minutes')
);