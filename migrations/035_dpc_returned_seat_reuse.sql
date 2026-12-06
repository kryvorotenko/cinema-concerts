-- Keep assignment history while allowing a seat to enter the waitlist again.
ALTER TABLE returned_reserves DROP CONSTRAINT returned_reserves_performance_id_seat_id_key;
CREATE UNIQUE INDEX returned_reserves_one_ready_seat
    ON returned_reserves(performance_id, seat_id) WHERE status = 'ready';
