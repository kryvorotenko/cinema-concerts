import argparse
import base64
import json
import os
import socket
import struct
import subprocess
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from time import monotonic, sleep
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from test_web_lr4 import request


class NotificationsTest(unittest.TestCase):
    def compose(self, *args, data=None):
        result = subprocess.run(
            ["docker", "compose", "-p", settings.project, *args],
            input=data, encoding="utf-8", errors="replace", capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def sql(self, statement):
        return self.compose(
            "exec", "-T", "postgres", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-U", "app", "-d", "app",
            data=statement,
        )

    def http(self, path, *, cookie=None, method="GET", body=None, headers=None):
        auth = {"Cookie": cookie} if cookie else {}
        return request(settings.api, path, method=method, body=body,
                       headers={"Origin": settings.origin, **auth, **(headers or {})})

    def login(self, user):
        status, headers, body = self.http(
            "/v1/auth/login", method="POST", body={"login": f"{user}@example.test", "password": "alice-pass"},
        )
        self.assertEqual(status, 200, body)
        return headers["Set-Cookie"].split(";", 1)[0]

    def setUp(self):
        self.user = "lr5-" + uuid4().hex
        password_hash = "scrypt$16384$8$1$oaGhoaGhoaGhoaGhoaGhoQ==$blxU5QK4yh3jn0z8V6tZ2ukcdVZkjpAdiNJGU0Omc5s="
        self.sql(f"""
            INSERT INTO users (id, email, display_name, password_hash) VALUES
                ('{self.user}', '{self.user}@example.test', 'Viewer', '{password_hash}'),
                ('{self.user}-other', '{self.user}-other@example.test', 'Other', '{password_hash}');
            INSERT INTO venues VALUES ('{self.user}', 'Cinema', 'Kharkiv');
            INSERT INTO events (id, title, kind) VALUES ('{self.user}', 'Concert', 'concert');
            INSERT INTO screenings (id, event_id, venue_id, starts_at, duration_min)
            VALUES ('{self.user}', '{self.user}', '{self.user}', now() + interval '1 day', 90);
            INSERT INTO seat_categories (id, screening_id, name, capacity, available, price_minor)
            VALUES ('{self.user}', '{self.user}', 'Standard', 10, 5, 6500);
        """)
        self.cookie = self.login(self.user)

    def ticket(self, cookie=None):
        status, headers, body = self.http("/v1/ws-tickets", cookie=cookie or self.cookie, method="POST")
        self.assertEqual(status, 201, body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        expires = datetime.fromisoformat(body["expires_at"].replace("Z", "+00:00"))
        self.assertGreater((expires - datetime.now(timezone.utc)).total_seconds(), 0)
        self.assertLessEqual((expires - datetime.now(timezone.utc)).total_seconds(), 31)
        return body["ticket"]

    def ws(self, gateway, *, ticket=None, cookie=None, origin=None):
        url = gateway + "/v1/ws?" + urlencode({"ticket": ticket or self.ticket(cookie)})
        return connect(url, origin=origin or settings.origin, open_timeout=5, close_timeout=1, proxy=None)

    def hello(self, ws):
        body = json.loads(ws.recv(timeout=5))
        self.assertEqual(body["type"], "hello")
        return body["gateway"]

    def head(self, cookie=None):
        status, _, body = self.http("/v1/me/notifications/head", cookie=cookie or self.cookie)
        self.assertEqual(status, 200)
        return body["position"]

    def history(self, after, through, cookie=None, limit=50):
        query = urlencode({"after": after, "through": through, "limit": limit})
        status, _, body = self.http(f"/v1/me/notifications?{query}", cookie=cookie or self.cookie)
        self.assertEqual(status, 200)
        return body["items"]

    def pay(self):
        booking = "hold-" + uuid4().hex
        self.sql(f"""
            INSERT INTO bookings (id, user_id, screening_id, category_id, seats, holder_name, hold_expires_at)
            VALUES ('{booking}', '{self.user}', '{self.user}', '{self.user}', 1, 'Viewer', now() + interval '10 min');
        """)
        status, _, body = self.http(
            f"/v1/holds/{booking}/payments", cookie=self.cookie, method="POST",
            headers={"Idempotency-Key": uuid4().hex},
        )
        self.assertEqual(status, 202, body)
        return body["id"]

    def notification(self, ws, operation):
        item = json.loads(ws.recv(timeout=25))
        self.assertEqual(item.pop("type"), "notification")
        self.assertIn(item["kind"], {"payment.succeeded", "payment.failed"})
        self.assertEqual(item["payload"]["operation_id"], operation)
        return item

    def repeat_notification(self, operation):
        event = self.sql(f"""
            SELECT json_build_object('id', id, 'type', event_type, 'aggregate_id', aggregate_id,
                'aggregate_version', aggregate_version, 'occurred_at', occurred_at, 'payload', payload)
            FROM outbox WHERE topic = 'notifications' AND payload->>'operation_id' = '{operation}';
        """)
        self.compose("exec", "-T", "app-a", "python", "-", data=f"""
import asyncio, json
from app import broker, config

async def repeat():
    event = json.loads({event!r})
    async with await broker.start_producer() as producer:
        await broker.send(producer, config.TOPIC_NOTIFICATIONS, event["aggregate_id"], event)

asyncio.run(repeat())
""")

    def test_ticket_and_session_scoped_logout(self):
        self.assertEqual(self.http("/v1/ws-tickets", method="POST")[0], 401)
        self.assertEqual(self.http("/v1/me/notifications/head")[0], 401)
        self.assertEqual(self.http("/v1/ws-tickets", cookie=self.cookie, method="POST",
                                   headers={"Origin": "http://foreign.example"})[0], 403)
        ticket = self.ticket()
        with self.assertRaises(InvalidStatus):
            self.ws(settings.gateway_a, ticket=ticket, origin="http://foreign.example")
        with ThreadPoolExecutor(max_workers=2) as executor:
            attempts = [executor.submit(self.ws, url, ticket=ticket)
                        for url in (settings.gateway_a, settings.gateway_b)]
        opened = []
        for attempt in attempts:
            try:
                opened.append(attempt.result())
            except InvalidStatus as exc:
                self.assertEqual(exc.response.status_code, 403)
        for ws in opened:
            self.addCleanup(ws.close)
        self.assertEqual(len(opened), 1)
        self.hello(opened[0])

        expired = self.ticket()
        self.compose("exec", "-T", "app-a", "python", "-", data=f"""
import hashlib, os, psycopg
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    conn.execute("UPDATE ws_tickets SET expires_at = clock_timestamp() WHERE ticket_hash = %s",
                 (hashlib.sha256({expired!r}.encode()).hexdigest(),))
""")
        with self.assertRaises(InvalidStatus):
            self.ws(settings.gateway_a, ticket=expired)

        sibling = self.login(self.user)
        unused = self.ticket()
        with self.ws(settings.gateway_b) as second, self.ws(settings.gateway_a, cookie=sibling) as independent:
            self.hello(second)
            self.hello(independent)
            self.assertEqual(self.http("/v1/auth/logout", cookie=self.cookie, method="POST")[0], 204)
            for ws in (opened[0], second):
                with self.assertRaises(ConnectionClosed) as closed:
                    ws.recv(timeout=5)
                self.assertEqual(closed.exception.rcvd.code, 1008)
            self.assertTrue(independent.ping().wait(3))
            with self.assertRaises(InvalidStatus):
                self.ws(settings.gateway_b, ticket=unused)

    def test_two_gateways_and_reconnect_replay(self):
        other = self.login(self.user + "-other")
        with self.ws(settings.gateway_a) as a, self.ws(settings.gateway_b) as b, self.ws(settings.proxy, cookie=other) as c:
            self.assertEqual(self.hello(a), "gateway-a")
            self.assertEqual(self.hello(b), "gateway-b")
            self.assertIn(self.hello(c), {"gateway-a", "gateway-b"})
            first = self.pay()
            item = self.notification(a, first)
            self.assertEqual(self.notification(b, first), item)
            with self.assertRaises(TimeoutError):
                c.recv(timeout=1)
            self.assertEqual(self.head(other), 0)
            self.assertEqual(self.history(0, item["position"], other), [])

            self.repeat_notification(first)
            next_operation = self.pay()
            applied = self.notification(a, next_operation)
            self.assertEqual(self.notification(b, next_operation), applied)
            b.close()
            missed_item = self.notification(a, self.pay())
            with self.ws(settings.gateway_b) as reconnected:
                self.hello(reconnected)
                overlapping = self.pay()
                overlapping_item = self.notification(reconnected, overlapping)
                head = self.head()
                self.assertEqual(head, overlapping_item["position"])
                replay = self.history(applied["position"], head, limit=1)
                replay += self.history(replay[-1]["position"], head)
                self.assertEqual(replay, [missed_item, overlapping_item])
                merged = {record["position"]: record for record in [*replay, overlapping_item]}
                self.assertEqual(list(merged.values()), replay)

    def test_positions_follow_commit_order(self):
        result = self.compose("exec", "-T", "app-a", "python", "-", data=f"""
import os
import threading
import psycopg

url = os.environ["DATABASE_URL"]
insert = "INSERT INTO notifications (id, user_id, type, payload) VALUES (%s, %s, 'test', '{{}}') RETURNING sequence_id"
user = {self.user!r}
result = []

with psycopg.connect(url) as first, psycopg.connect(url, autocommit=True) as observer:
    earlier = first.execute(insert, (user + '-first', user)).fetchone()[0]
    def write():
        with psycopg.connect(url) as second:
            second.execute("SET application_name = 'lr5-position-test'")
            result.append(second.execute(insert, (user + '-second', user)).fetchone()[0])
    thread = threading.Thread(target=write)
    thread.start()
    import time
    for _ in range(100):
        if observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = 'lr5-position-test' AND wait_event = 'advisory'"
        ).fetchone()[0]:
            break
        time.sleep(.01)
    else:
        raise AssertionError("Second writer did not wait for the first")
    assert observer.execute("SELECT count(*) FROM notifications WHERE user_id = %s", (user,)).fetchone()[0] == 0
    first.commit()
    thread.join(5)
    assert result and earlier < result[0]
    print(earlier, result[0])
""")
        first, second = map(int, result.split())
        self.assertEqual([item["position"] for item in self.history(0, second)], [first, second])

    def test_proxy_heartbeat_detects_idle_peer_without_pong(self):
        address = urlsplit(settings.proxy)
        with socket.create_connection((address.hostname, address.port), timeout=25) as peer, peer.makefile("rb") as stream:
            key = base64.b64encode(os.urandom(16)).decode()
            peer.sendall((
                f"GET /v1/ws?ticket={self.ticket()} HTTP/1.1\r\nHost: {address.netloc}\r\n"
                f"Origin: {settings.origin}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode())
            self.assertIn(b" 101 ", stream.readline())
            while (header := stream.readline()) != b"\r\n":
                self.assertTrue(header, "Connection closed during the WebSocket handshake")
            opcodes = []
            while 8 not in opcodes:
                opcode, size = stream.read(2)
                opcodes.append(opcode & 15)
                if size == 126:
                    size = struct.unpack("!H", stream.read(2))[0]
                data = stream.read(size)
            self.assertIn(9, opcodes)
            self.assertEqual(struct.unpack("!H", data[:2])[0], 1011)

    def test_slow_sender_buffer_and_timeout(self):
        self.compose("exec", "-T", "gateway-a", "python", "-", data="""
import asyncio
from unittest.mock import patch
from app import gateway

class StalledSocket:
    query_params = {"ticket": "t" * 43}
    headers = {"origin": gateway.config.CLIENT_ORIGIN}

    def __init__(self):
        self.writing = asyncio.Event()
        self.closed_with = None

    async def accept(self):
        pass

    async def send_json(self, value):
        self.writing.set()
        await asyncio.Future()

    async def receive(self):
        return await asyncio.Future()

    async def close(self, code):
        self.closed_with = code

async def check():
    from unittest.mock import AsyncMock

    socket = StalledSocket()
    consume = AsyncMock(return_value={"session_hash": "session", "user_id": "user"})
    head = AsyncMock(return_value=0)
    registering = asyncio.Event()
    registered = asyncio.Event()

    async def register(*args):
        registering.set()
        await registered.wait()

    with (patch.object(gateway.ws_tickets, "consume", consume), patch.object(gateway.notification_feed, "head", head),
          patch.object(gateway.gateway_registry, "register", register),
          patch.object(gateway.gateway_registry, "remove", AsyncMock())):
        task = asyncio.create_task(gateway.notifications(socket))
        await asyncio.wait_for(registering.wait(), 1)
        assert "user" not in gateway.connections
        registered.set()
        await asyncio.wait_for(socket.writing.wait(), 1)
        slow = next(iter(gateway.connections["user"]))
        for position in range(1, gateway.BUFFER_SIZE + 2):
            slow.offer(position)
        assert slow.pending.qsize() == gateway.BUFFER_SIZE
        await asyncio.wait_for(task, 1)
        assert socket.closed_with == 1013 and "user" not in gateway.connections
    stalled = gateway.Connection(StalledSocket(), 'session', 'user', 0)
    with patch.object(gateway, 'SEND_TIMEOUT', 0.01):
        try:
            await stalled.send({})
        except TimeoutError:
            assert stalled.closed.is_set() and stalled.close_code == 1013
        else:
            raise AssertionError("Stalled write did not time out")

asyncio.run(check())
""")
        with self.ws(settings.gateway_a) as first:
            self.hello(first)
            before = self.notification(first, self.pay())["position"]
        with self.ws(settings.gateway_b) as observer:
            self.hello(observer)
            missed = self.notification(observer, self.pay())
        with self.ws(settings.gateway_a) as resumed:
            self.hello(resumed)
            self.assertEqual(self.history(before, self.head()), [missed])

    def wait_for(self, read, predicate, seconds=25):
        deadline = monotonic() + seconds
        result = None
        while monotonic() < deadline:
            try:
                result = read()
                if predicate(result):
                    return result
            except OSError as exc:
                result = exc
            sleep(0.2)
        self.fail(f"Timed out, last observation: {result!r}")

    def presence(self):
        status, _, data = self.http("/v1/me/presence", cookie=self.cookie)
        self.assertEqual(status, 200)
        return data

    def wait_gateway(self, url):
        base = url.replace("wss://", "https://").replace("ws://", "http://")
        self.wait_for(lambda: request(base, "/ready")[0], lambda status: status == 200)

    def prune(self):
        self.compose("exec", "-T", "app-a", "python", "-", data="""
import asyncio
from app import db, notification_feed
async def run():
    await db.open_pool()
    try:
        await notification_feed.prune()
    finally:
        await db.close_pool()
asyncio.run(run())
""")

    def test_registry_lease_presence_and_crash(self):
        self.assertEqual(self.http("/v1/me/presence")[0], 401)
        self.assertFalse(self.presence()["online"])
        with self.ws(settings.gateway_a) as a, self.ws(settings.gateway_b) as b, self.ws(settings.gateway_b) as extra:
            for ws in (a, b, extra):
                self.hello(ws)
            self.assertEqual(self.presence()["connections"], 3)
            extra.close()
            self.wait_for(self.presence, lambda result: result["connections"] == 2)
            lease = f"FROM web_gateway_connections WHERE user_id = '{self.user}' AND gateway = 'gateway-a'"
            started = monotonic()
            self.compose("kill", "-s", "SIGKILL", "gateway-a")
            try:
                with self.assertRaises(ConnectionClosed):
                    a.recv(timeout=5)
                self.assertEqual(self.presence()["connections"], 2)
                self.assertEqual(self.sql(f"SELECT count(*) {lease};"), "1")
                remaining = self.wait_for(self.presence, lambda result: result["connections"] == 1)
                self.assertEqual(remaining["gateways"], [{"gateway": "gateway-b", "connections": 1}])
                delay = round(monotonic() - started, 2)
                self.assertEqual(self.sql(f"SELECT count(*) {lease};"), "1")
                self.prune()
                self.assertEqual(self.sql(f"SELECT count(*) {lease};"), "0")
                self.notification(b, self.pay())
            finally:
                self.compose("start", "gateway-a")
            self.wait_gateway(settings.gateway_a)
            with self.ws(settings.gateway_a) as restored:
                self.hello(restored)
                self.assertEqual(self.presence()["connections"], 2)
                operation = self.pay()
                self.assertEqual(self.notification(restored, operation), self.notification(b, operation))
        self.wait_for(self.presence, lambda result: not result["online"])
        print(f"Registry: stale route became invisible after {delay}s; cleanup removed it; reconnect restored routing", flush=True)

    def sse(self, after=0, last=None):
        headers = {"Cookie": self.cookie, "Origin": settings.origin}
        if last is not None:
            headers["Last-Event-ID"] = str(last)
        return urlopen(Request(settings.api + f"/v1/sse?after={after}", headers=headers), timeout=15)

    def next_sse(self, stream):
        fields = {}
        while line := stream.readline().decode().strip("\r\n"):
            if not line.startswith(":"):
                name, _, value = line.partition(": ")
                fields[name] = value
        if not fields:
            return None
        return int(fields["id"]), json.loads(fields["data"])

    def sse_notification(self, stream, operation):
        for _ in range(4):
            record = self.next_sse(stream)
            if record:
                position, data = record
                self.assertEqual(data["position"], position)
                self.assertEqual(data["payload"]["operation_id"], operation)
                return position
        self.fail("No SSE notification")

    def test_sse_delivery_and_last_event_id(self):
        self.assertEqual(self.http("/v1/sse")[0], 401)
        self.assertEqual(self.http("/v1/sse", cookie=self.cookie, headers={"Origin": "http://invalid.test"})[0], 403)
        with self.sse() as stream:
            self.assertEqual(stream.headers.get_content_type(), "text/event-stream")
            self.assertEqual(stream.headers["Access-Control-Allow-Origin"], settings.origin)
            first = self.sse_notification(stream, self.pay())
        operation = self.pay()
        with self.sse(last=first) as stream:
            second = self.sse_notification(stream, operation)
            self.assertGreater(second, first)
        self.assertEqual([item["position"] for item in self.history(0, self.head())], [first, second])

    def test_retention_snapshot_and_resume(self):
        with self.ws(settings.gateway_b) as ws:
            self.hello(ws)
            expired = self.notification(ws, self.pay())["position"]
            latest = self.notification(ws, self.pay())["position"]
        self.sql(f"UPDATE notifications SET created_at = now() - interval '30 days' WHERE sequence_id = {expired};")
        self.prune()
        for path in ("/v1/me/notifications?after=0", "/v1/sse?after=0"):
            status, headers, _ = self.http(path, cookie=self.cookie)
            self.assertEqual(status, 410)
            self.assertEqual(headers["Cache-Control"], "no-store")
        status, _, snapshot = self.http("/v1/me/notifications/snapshot", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertEqual(snapshot["position"], latest)
        self.assertEqual([item["position"] for item in snapshot["items"]], [latest])
        self.assertEqual([item["position"] for item in self.history(expired, latest)], [latest])
        self.sql(f"UPDATE notifications SET created_at = now() - interval '30 days' WHERE sequence_id = {latest};")
        self.prune()
        self.assertEqual(self.head(), latest)
        self.assertEqual(self.http("/v1/me/notifications/snapshot", cookie=self.cookie)[2], {"items": [], "position": latest})
        with self.sse(last=latest) as stream:
            recovered = self.sse_notification(stream, self.pay())
        self.assertGreater(recovered, latest)
        self.assertEqual([item["position"] for item in self.history(latest, recovered)], [recovered])

    def open_client(self, stack):
        ws = stack.enter_context(self.ws(settings.proxy))
        return self.hello(ws), ws

    def memory(self):
        ids = [self.compose("ps", "-q", name) for name in ("gateway-a", "gateway-b")]
        lines = subprocess.check_output(["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids],
                                        text=True, timeout=20).splitlines()
        return {row["Name"].split("-gateway-")[-1][0]: row["MemUsage"].split(" / ")[0]
                for row in map(json.loads, lines)}

    def test_load_100_connections(self):
        if not settings.load:
            self.skipTest("Pass --load for the connection experiments")
        baseline = self.memory()
        with ExitStack() as stack:
            sockets = [self.open_client(stack) for _ in range(100)]
            distribution = dict(sorted(Counter(gateway for gateway, _ in sockets).items()))
            self.assertEqual(distribution, {"gateway-a": 50, "gateway-b": 50})
            self.assertEqual(self.presence()["connections"], 100)
            loaded = self.memory()
            operation = self.pay()
            for _, ws in sockets:
                self.notification(ws, operation)
        self.wait_for(self.presence, lambda result: not result["online"])
        print(f"Load: {distribution}, memory before={baseline}, memory under load={loaded}, delivered=100/100", flush=True)

    def test_least_conn_restart_20_connections(self):
        if not settings.load:
            self.skipTest("Pass --load for the connection experiments")
        self.wait_gateway(settings.gateway_a)
        self.wait_gateway(settings.gateway_b)
        sleep(2.2)
        with ExitStack() as stack:
            before = [self.open_client(stack) for _ in range(20)]
            initial = Counter(gateway for gateway, _ in before)
            self.assertEqual(initial, {"gateway-a": 10, "gateway-b": 10})
            self.compose("restart", "gateway-a")
            for gateway, ws in before:
                if gateway == "gateway-a":
                    with self.assertRaises(ConnectionClosed):
                        ws.recv(timeout=10)
                else:
                    self.assertTrue(ws.ping().wait(3))
            self.wait_gateway(settings.gateway_a)
            sleep(2.2)
            survivors = [(gateway, ws) for gateway, ws in before if gateway == "gateway-b"]
            clients = survivors + [self.open_client(stack) for _ in range(10)]
            after = Counter(gateway for gateway, _ in clients)
            self.assertEqual(after, {"gateway-a": 10, "gateway-b": 10})
            operation = self.pay()
            for _, ws in clients:
                self.notification(ws, operation)
        print(f"Least connections: before={dict(initial)}, after={dict(after)}, original survivors={len(survivors)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--api", default="http://localhost:28080")
    parser.add_argument("--proxy", default="ws://localhost:28080")
    parser.add_argument("--gateway-a", default="ws://localhost:28092")
    parser.add_argument("--gateway-b", default="ws://localhost:28093")
    parser.add_argument("--origin", default="http://localhost:8081")
    parser.add_argument("--load", action="store_true")
    settings, tests = parser.parse_known_args()
    unittest.main(argv=[__file__, *tests], verbosity=2)
