-- A physical seat may be returned again after a later waitlist ticket is refunded.
ALTER TABLE web_returned_seat_reserves DROP CONSTRAINT web_returned_seat_reserves_seat_id_key;
CREATE UNIQUE INDEX web_returned_reserves_one_pending_seat
    ON web_returned_seat_reserves(seat_id) WHERE status = 'reserved';
