-- Web owns the returned physical seat until the DPC waitlist assignment is fulfilled.
CREATE TABLE web_returned_seat_reserves (
    id text PRIMARY KEY,
    source_ticket_id text NOT NULL UNIQUE REFERENCES tickets(id),
    source_booking_id text NOT NULL UNIQUE REFERENCES bookings(id),
    performance_id text NOT NULL REFERENCES screenings(id),
    category_id text NOT NULL REFERENCES seat_categories(id),
    seat_id text NOT NULL UNIQUE REFERENCES seats(id),
    status text NOT NULL DEFAULT 'reserved' CHECK (status IN ('reserved', 'issued')),
    dpc_notified_at timestamptz,
    assignment_id text UNIQUE,
    target_booking_id text UNIQUE REFERENCES bookings(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    issued_at timestamptz,
    CHECK ((status = 'reserved' AND assignment_id IS NULL AND target_booking_id IS NULL AND issued_at IS NULL)
        OR (status = 'issued' AND assignment_id IS NOT NULL AND target_booking_id IS NOT NULL AND issued_at IS NOT NULL))
);
CREATE INDEX web_returned_reserves_pending ON web_returned_seat_reserves(created_at, id)
    WHERE status = 'reserved';
