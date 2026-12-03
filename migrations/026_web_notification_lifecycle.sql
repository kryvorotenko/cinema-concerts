CREATE TABLE web_gateway_connections (
    connection_id uuid PRIMARY KEY,
    user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    gateway text NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE INDEX web_gateway_connections_user_idx ON web_gateway_connections (user_id, expires_at);
CREATE INDEX web_gateway_connections_expiry_idx ON web_gateway_connections (expires_at);

CREATE TABLE web_notification_floor (
    user_id text PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    position bigint NOT NULL CHECK (position > 0)
);
