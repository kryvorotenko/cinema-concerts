import argparse
import json
import subprocess
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def request(base, path, *, method="GET", body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json", **(headers or {})}
    try:
        response = urlopen(Request(base + path, data, headers, method=method), timeout=15)
    except HTTPError as exc:
        response = exc
    with response:
        content = response.read()
        return response.status, response.headers, json.loads(content) if content else None


class PaymentsTest(unittest.TestCase):
    def compose(self, *args, data=None):
        result = subprocess.run(
            ["docker", "compose", "-p", settings.project, "--profile", "async", *args],
            input=data, encoding="utf-8", errors="replace", capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def sql(self, statement):
        return self.compose(
            "exec", "-T", "postgres", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "app", "-d", "app",
            data=statement,
        )

    def setUp(self):
        self.prefix = "lr4-" + uuid4().hex
        password_hash = "scrypt$16384$8$1$oaGhoaGhoaGhoaGhoaGhoQ==$blxU5QK4yh3jn0z8V6tZ2ukcdVZkjpAdiNJGU0Omc5s="
        self.sql(f"""
            INSERT INTO users (id, email, display_name, password_hash) VALUES
                ('{self.prefix}', '{self.prefix}@example.test', 'Owner', '{password_hash}'),
                ('{self.prefix}-other', '{self.prefix}-other@example.test', 'Other', '{password_hash}');
            INSERT INTO venues (id, name, city) VALUES ('{self.prefix}', 'Cinema', 'Kharkiv');
            INSERT INTO events (id, title, kind) VALUES ('{self.prefix}', 'Film', 'cinema');
            INSERT INTO screenings (id, event_id, venue_id, starts_at, duration_min)
            VALUES ('{self.prefix}', '{self.prefix}', '{self.prefix}', now() + interval '1 day', 90);
            INSERT INTO seat_categories (id, screening_id, name, capacity, available, price_minor)
            VALUES ('{self.prefix}', '{self.prefix}', 'Standard', 10, 5, 6500);
        """)
        self.owner = self.login(self.prefix)
        self.other = self.login(self.prefix + "-other")

    def login(self, user):
        status, headers, _ = request(
            settings.api, "/v1/auth/login", method="POST",
            body={"login": user + "@example.test", "password": "alice-pass"},
        )
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].split(";", 1)[0]

    def booking(self, suffix, lifetime=600):
        booking = f"{self.prefix}-{suffix}"
        self.sql(f"""
            INSERT INTO bookings (id, user_id, screening_id, category_id, seats, holder_name,
                                  created_at, hold_expires_at)
            VALUES ('{booking}', '{self.prefix}', '{self.prefix}', '{self.prefix}', 1, 'Owner',
                    now() - interval '10 minutes',
                    now() + make_interval(secs => {lifetime}));
        """)
        return booking

    def pay(self, booking, key, *, owner=None, base=None, body=None, extra=None):
        headers = {"Cookie": self.owner if owner is None else owner, **(extra or {})}
        if key is not None:
            headers["Idempotency-Key"] = key
        return request(base or settings.api, f"/v1/holds/{booking}/payments", method="POST", body=body, headers=headers)

    def operation(self, path, owner=None):
        return request(settings.peer, path, headers={"Cookie": self.owner if owner is None else owner})

    def wait_for(self, read, predicate):
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            value = read()
            if predicate(value):
                return value
            time.sleep(0.2)
        self.fail(f"Timed out waiting for state, last response {value!r}")

    def start(self, booking, key):
        status, headers, body = self.pay(booking, key)
        self.assertEqual(status, 202, body)
        self.assertEqual(body, {"id": body["id"], "status": "pending", "version": 1, "result": None})
        self.assertGreater(int(headers["Retry-After"]), 0)
        self.assertEqual(headers["Location"], f"/v1/operations/{body['id']}")
        return body["id"], headers["Location"]

    def final_state(self, location, expected):
        status, headers, body = self.wait_for(
            lambda: self.operation(location), lambda res: res[0] == 200 and res[2]["status"] in {"succeeded", "failed"},
        )
        self.assertEqual(status, 200)
        self.assertIsNone(headers["Retry-After"])
        self.assertEqual(body["status"], expected, body)
        self.assertIsInstance(body["result"], dict)
        return body

    def effects(self, operation):
        status, _, body = request(settings.sim, f"/effects?key={operation}")
        self.assertEqual(status, 200)
        return body["effects"][operation]

    def outcome_counts(self, booking, operation):
        return self.sql(f"""
            SELECT (SELECT count(*) FROM tickets WHERE booking_id = '{booking}'),
                   (SELECT count(*) FROM notifications WHERE operation_id = '{operation}'),
                   (SELECT count(*) FROM outbox WHERE payload->>'operation_id' = '{operation}'),
                   (SELECT count(*) FROM processed_messages pm JOIN outbox o ON o.id = pm.event_id
                    WHERE o.payload->>'operation_id' = '{operation}');
        """)

    def test_http_auth_idempotency_and_expiry(self):
        booking = self.booking("held")
        other_booking = self.booking("another")
        expired = self.booking("expired", -1)
        key = self.prefix + "-key"
        self.assertEqual(self.pay(booking, key, owner="")[0], 401)
        foreign = self.pay(booking, key, owner=self.other)
        self.assertEqual(self.pay(booking, key, owner=self.other, extra={"X-User-ID": self.prefix})[0], 404)
        missing = self.pay(self.prefix + "-missing", key, owner=self.other)
        self.assertEqual(foreign[0], 404)
        self.assertEqual(foreign[2]["type"], missing[2]["type"])
        self.assertEqual(self.pay(booking, None)[0], 400)
        self.assertEqual(self.pay(booking, key, body={"user_id": self.prefix})[0], 422)
        self.assertEqual(self.pay(booking, key, extra={"Origin": "http://foreign.example"})[0], 403)
        self.assertEqual(self.pay(expired, key)[0], 409)
        origin = {"Origin": settings.origin}
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(self.pay, booking, key, extra=origin)
            second = executor.submit(self.pay, booking, key, base=settings.peer, extra=origin)
        status, headers, body = first.result()
        self.assertEqual(status, 202, body)
        self.assertEqual(second.result()[0], 202, second.result()[2])
        self.assertEqual(body, second.result()[2])
        self.assertEqual(headers["Access-Control-Allow-Origin"], settings.origin)
        self.assertEqual(headers["Access-Control-Allow-Credentials"], "true")
        self.assertIn("location", headers["Access-Control-Expose-Headers"].lower())
        location = headers["Location"]
        self.assertEqual(self.pay(other_booking, key)[0], 422)
        self.assertEqual(self.pay(booking, uuid4().hex)[0], 409)
        self.assertEqual(self.operation(location, "")[0], 401)
        self.assertEqual(self.operation(location, self.other)[0], 404)
        self.assertEqual(self.operation(location)[0], 200)
        self.final_state(location, "succeeded")
        self.assertEqual(self.pay(booking, key)[2], body)
        self.assertEqual(self.outcome_counts(booking, body["id"]), "1|1|3|1")
        status, _, _ = request(
            settings.api, "/v1/auth/logout", method="POST", headers={"Cookie": self.owner},
        )
        self.assertEqual(status, 204)
        self.assertEqual(self.operation(location)[0], 401)

    def test_fault_recovery_and_duplicate_message(self):
        booking = self.booking("faults")
        for service, marker in (
            ("publisher", "publisher_before_send"),
            ("worker", "after_external_before_commit"),
        ):
            self.compose("exec", "-T", service, "touch", f"/faults/{marker}")
        operation, location = self.start(booking, uuid4().hex)
        final = self.final_state(location, "succeeded")
        self.assertEqual(final["version"], 3)
        self.assertEqual(self.effects(operation)["effects"], 1)
        event = self.sql(f"""
            SELECT json_build_object('id', id, 'type', event_type, 'aggregate_id', aggregate_id,
                'aggregate_version', aggregate_version, 'occurred_at', occurred_at, 'payload', payload)
            FROM outbox WHERE event_type = 'payment.requested' AND payload->>'operation_id' = '{operation}';
        """)
        self.compose("exec", "-T", "worker", "python", "-", data=f"""
import asyncio
import json
from aiokafka import AIOKafkaConsumer, TopicPartition
from app import broker, config
async def replay():
    producer = await broker.start_producer()
    async with producer:
        event = json.loads({event!r})
        record = await producer.send_and_wait(
            config.TOPIC_DOMAIN_EVENTS, key=event["aggregate_id"].encode(), value=json.dumps(event).encode(),
        )
    partition = TopicPartition(record.topic, record.partition)
    async with AIOKafkaConsumer(bootstrap_servers=config.KAFKA_BOOTSTRAP, group_id=config.GROUP_ID) as observer:
        async with asyncio.timeout(15):
            while (await observer.committed(partition) or 0) <= record.offset:
                await asyncio.sleep(0.2)
asyncio.run(replay())
""")
        self.assertEqual(self.outcome_counts(booking, operation), "1|1|3|1")
        self.assertEqual(self.effects(operation)["effects"], 1)
        self.assertEqual(self.operation(location)[2], final)
        logs = self.compose("logs", "--no-color", "publisher", "worker")
        for marker in ("publisher_before_send", "after_external_before_commit"):
            self.assertTrue(any("fault.hit" in line and marker in line for line in logs.splitlines()))

    def test_temporary_unavailability(self):
        booking = self.booking("retry")
        before = self.compose("logs", "--no-color", "worker").count("RuntimeError: payment provider temporarily unavailable")
        status, _, _ = request(settings.sim, "/admin/unavailable?seconds=5", method="POST")
        self.assertEqual(status, 200)
        operation, location = self.start(booking, uuid4().hex)
        _, headers, running = self.wait_for(lambda: self.operation(location), lambda res: res[2]["status"] == "running")
        self.assertEqual(running["version"], 2)
        self.assertGreater(int(headers["Retry-After"]), 0)
        self.assertEqual(self.final_state(location, "succeeded")["version"], 3)
        self.assertEqual(self.effects(operation)["effects"], 1)
        self.assertEqual(self.outcome_counts(booking, operation), "1|1|3|1")
        after = self.compose("logs", "--no-color", "worker").count("RuntimeError: payment provider temporarily unavailable")
        self.assertGreater(after, before)

    def test_expiry_before_worker_and_after_charge(self):
        early = self.booking("before")
        self.compose("stop", "publisher")
        try:
            operation, location = self.start(early, uuid4().hex)
            self.sql(f"UPDATE bookings SET hold_expires_at = clock_timestamp() WHERE id = '{early}';")
        finally:
            self.compose("start", "publisher")
        self.assertEqual(self.final_state(location, "failed")["result"]["reason"], "hold_unavailable")
        self.assertEqual(self.effects(operation)["effects"], 0)
        self.assertEqual(self.outcome_counts(early, operation), "0|1|3|1")

        late = self.booking("after")
        self.compose("exec", "-T", "worker", "touch", "/faults/after_external_before_commit")
        operation, location = self.start(late, uuid4().hex)
        self.wait_for(lambda: self.operation(location), lambda res: res[2]["status"] == "running")
        self.sql(f"UPDATE bookings SET hold_expires_at = clock_timestamp() WHERE id = '{late}';")
        self.assertEqual(self.final_state(location, "failed")["result"]["review_required"], True)
        self.assertEqual(self.effects(operation)["effects"], 1)
        self.assertEqual(self.outcome_counts(late, operation), "0|1|3|1")
        self.assertEqual(self.sql(f"SELECT type FROM notifications WHERE operation_id = '{operation}';"),
                         "payment.review_required")

    def test_business_decline(self):
        if not settings.reject:
            self.skipTest("Requires a simulator configured to reject every payment")
        booking = self.booking("declined")
        operation, location = self.start(booking, uuid4().hex)
        final = self.final_state(location, "failed")
        self.assertEqual(final["result"]["status"], "rejected")
        self.assertEqual(final["version"], 3)
        self.assertEqual(self.effects(operation)["effects"], 0)
        self.assertEqual(self.outcome_counts(booking, operation), "0|1|3|1")
        self.assertEqual(self.pay(booking, uuid4().hex)[0], 202)

    def test_lab3_created_hold(self):
        if not settings.lab3_holds:
            self.skipTest("Requires the Lab 3 hold router")
        status, _, booking = request(
            settings.api, "/v1/holds", method="POST",
            body={"category_id": self.prefix, "seats": 1},
            headers={"Cookie": self.owner, "Idempotency-Key": uuid4().hex},
        )
        self.assertEqual(status, 201, booking)
        operation, location = self.start(booking["id"], uuid4().hex)
        self.final_state(location, "succeeded")
        self.assertEqual(self.outcome_counts(booking["id"], operation), "1|1|3|1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--api", default="http://localhost:28001")
    parser.add_argument("--peer", default="http://localhost:28002")
    parser.add_argument("--sim", default="http://localhost:28090")
    parser.add_argument("--origin", default="http://localhost:8081")
    parser.add_argument("--reject", action="store_true")
    parser.add_argument("--lab3-holds", action="store_true")
    settings, tests = parser.parse_known_args()
    unittest.main(argv=[__file__, *tests], verbosity=2)
