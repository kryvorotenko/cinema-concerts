CREATE TABLE ws_tickets (
    ticket_hash text PRIMARY KEY,
    session_hash text NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE INDEX ws_tickets_session_idx ON ws_tickets (session_hash);

ALTER TABLE notifications ALTER COLUMN sequence_id DROP IDENTITY;
CREATE SEQUENCE web_notification_positions OWNED BY notifications.sequence_id;

SELECT setval('web_notification_positions', COALESCE(max(sequence_id), 1), max(sequence_id) IS NOT NULL)
FROM notifications;

CREATE FUNCTION web_assign_notification_position() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(83421, 5);
    NEW.sequence_id := nextval('web_notification_positions');
    RETURN NEW;
END;
$$;

CREATE TRIGGER web_notification_position
BEFORE INSERT ON notifications
FOR EACH ROW EXECUTE FUNCTION web_assign_notification_position();
