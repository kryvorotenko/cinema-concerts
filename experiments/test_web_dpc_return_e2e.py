"""Live C01: Web ticket return -> DPC waitlist -> exactly one Web ticket."""

import subprocess
import time
from uuid import uuid4

import httpx

WEB = "http://127.0.0.1:8001"
DPC = "http://127.0.0.1:8000"


def sql(query: str) -> str:
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "app", "-d", "app"],
        input=query, text=True, capture_output=True, check=True,
    )
    return result.stdout.strip()


def login(client: httpx.Client, user: str, password: str) -> str:
    response = client.post("/v1/auth/login", json={"login": user, "password": password})
    assert response.status_code == 200, response.text
    return response.headers["set-cookie"].split(";", 1)[0]


def wait(read, acceptable, seconds=45):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        response = read()
        if acceptable(response):
            return response
        time.sleep(0.25)
    raise AssertionError(f"Timed out: {response.status_code} {response.text}")


def run_once() -> bool:
    suffix = uuid4().hex
    buyer_one, buyer_two = "e2e-buyer-" + suffix, "e2e-buyer-second-" + suffix
    performance, category, only_seat = "e2e-show-" + suffix, "e2e-category-" + suffix, "e2e-seat-" + suffix
    sql("INSERT INTO users(id,email,display_name,password_hash) VALUES "
        f"('{buyer_one}','{buyer_one}@example.invalid','Waitlist buyer','unused'),"
        f"('{buyer_two}','{buyer_two}@example.invalid','Second waitlist buyer','unused');"
        f"INSERT INTO screenings(id,event_id,venue_id,starts_at,duration_min) "
        f"SELECT '{performance}',e.id,v.id,now()+interval '1 day',90 FROM (SELECT id FROM events LIMIT 1) e "
        f"CROSS JOIN (SELECT id FROM venues LIMIT 1) v;"
        f"INSERT INTO seat_categories(id,screening_id,name,capacity,available,price_minor) "
        f"VALUES ('{category}','{performance}','E2E',1,1,100);"
        f"INSERT INTO seats(id,screening_id,category_id,row_label,seat_number) "
        f"VALUES ('{only_seat}','{performance}','{category}','A',1)")
    with httpx.Client(base_url=WEB, timeout=10, trust_env=False) as web, httpx.Client(base_url=DPC, timeout=10, trust_env=False) as dpc:
        alice = login(web, "alice@example.invalid", "alice-pass")
        staff = login(web, "staff@example.invalid", "staff-pass")
        booking = web.post("/v1/holds", headers={"Cookie": alice, "Idempotency-Key": suffix},
                           json={"category_id": category, "seats": 1})
        assert booking.status_code == 201, booking.text
        booking_id = booking.json()["id"]
        seat = sql(f"SELECT seat_id FROM booking_seats WHERE booking_id='{booking_id}'")
        assert seat
        available = int(sql(f"SELECT available FROM seat_categories WHERE id='{category}'"))
        payment = web.post(f"/v1/holds/{booking_id}/payments", headers={"Cookie": alice, "Idempotency-Key": suffix + "pay"})
        assert payment.status_code == 202, payment.text
        operation = payment.json()["id"]
        final = wait(lambda: web.get(f"/v1/operations/{operation}", headers={"Cookie": alice}),
                     lambda r: r.status_code == 200 and r.json()["status"] in ("succeeded", "failed"), 90)
        if final.json()["status"] == "failed" and final.json()["result"].get("status") == "rejected":
            print(f"Payment simulator declined {operation}; retrying with a new isolated fixture")
            return False
        assert final.json()["status"] == "succeeded", final.text
        ticket = sql(f"SELECT id FROM tickets WHERE booking_id='{booking_id}'")
        assert ticket
        with httpx.Client(base_url=WEB, timeout=10, trust_env=False) as stranger:
            unauth = stranger.post(f"/v1/staff/tickets/{ticket}/return")
        nonstaff = web.post(f"/v1/staff/tickets/{ticket}/return", headers={"Cookie": alice})
        assert unauth.status_code == 401 and nonstaff.status_code == 403
        queue = dpc.post("/v1/waitlist", headers={"Authorization": "Bearer dev-token"}, json={
            "waitlist_id": "e2e-" + suffix, "performance_id": performance, "buyer_id": buyer_one})
        assert queue.status_code == 201, queue.text
        returned = web.post(f"/v1/staff/tickets/{ticket}/return", headers={"Cookie": staff})
        assert returned.status_code == 202, returned.text
        reserve = returned.json()["web_reserve_id"]
        assert sql(f"SELECT status FROM tickets WHERE id='{ticket}'") == "refunded"
        assert int(sql(f"SELECT available FROM seat_categories WHERE id='{category}'")) == available
        assert sql(f"SELECT count(*) FROM booking_seats WHERE seat_id='{seat}'") == "0"
        sql("UPDATE feature_flags SET enabled=true WHERE name='explicit-seats'")
        seat_map = web.get(f"/v1/categories/{category}/seats", headers={"Cookie": alice})
        sql("UPDATE feature_flags SET enabled=false WHERE name='explicit-seats'")
        assert seat_map.status_code == 200 and seat_map.json()["items"] == [
            {"id": seat, "row": "A", "number": 1, "free": False}], seat_map.text
        replay = web.post(f"/v1/staff/tickets/{ticket}/return", headers={"Cookie": staff})
        assert replay.status_code == 202 and replay.json()["web_reserve_id"] == reserve, replay.text
        assigned = wait(lambda: web.post(f"/v1/staff/waitlist/reserves/{reserve}/fulfill", headers={"Cookie": staff}),
                        lambda r: r.status_code == 200, 45)
        result = assigned.json()
        again = web.post(f"/v1/staff/waitlist/reserves/{reserve}/fulfill", headers={"Cookie": staff})
        assert again.status_code == 200 and again.json() == result, again.text
        assert sql(f"SELECT status FROM tickets WHERE id='{result['ticket_id']}'") == "valid"
        assert sql(f"SELECT user_id FROM bookings WHERE id='{result['booking_id']}'") == buyer_one
        assert sql(f"SELECT seat_id FROM booking_seats WHERE booking_id='{result['booking_id']}'") == seat
        assert int(sql(f"SELECT available FROM seat_categories WHERE id='{category}'")) == available
        assert sql(f"SELECT count(*) FROM tickets WHERE booking_id='{result['booking_id']}'") == "1"
        second_wait = dpc.post("/v1/waitlist", headers={"Authorization": "Bearer dev-token"}, json={
            "waitlist_id": "e2e-second-" + suffix, "performance_id": performance, "buyer_id": buyer_two})
        assert second_wait.status_code == 201, second_wait.text
        second_return = web.post(f"/v1/staff/tickets/{result['ticket_id']}/return", headers={"Cookie": staff})
        assert second_return.status_code == 202, second_return.text
        second_reserve = second_return.json()["web_reserve_id"]
        second = wait(lambda: web.post(f"/v1/staff/waitlist/reserves/{second_reserve}/fulfill", headers={"Cookie": staff}),
                      lambda r: r.status_code == 200, 45).json()
        assert second["ticket_id"] != result["ticket_id"]
        assert sql(f"SELECT user_id FROM bookings WHERE id='{second['booking_id']}'") == buyer_two
        assert sql(f"SELECT seat_id FROM booking_seats WHERE booking_id='{second['booking_id']}'") == seat
        assert int(sql(f"SELECT available FROM seat_categories WHERE id='{category}'")) == available
        print(f"PASS source={ticket} reserve={reserve} assignment={result['assignment_id']} target={result['ticket_id']} seat={seat}")
        return True


def main() -> None:
    for _ in range(10):
        if run_once():
            return
    raise AssertionError("Payment simulator declined ten independent attempts")


if __name__ == "__main__":
    main()
