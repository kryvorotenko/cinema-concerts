"""Exercise the shared nginx endpoint while replacing app-a and app-b one at a time."""

import json
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = "http://127.0.0.1:8080/v1/events"
LOGIN = "http://127.0.0.1:8080/v1/auth/login"
results = Counter()
lock = threading.Lock()
stop = threading.Event()
with urlopen(Request(LOGIN, data=json.dumps({"login": "alice@example.invalid", "password": "alice-pass"}).encode(),
                     headers={"Content-Type": "application/json"}, method="POST"), timeout=5) as reply:
    assert reply.status == 200
    cookie = reply.headers["Set-Cookie"].split(";", 1)[0]


def get_events():
    return urlopen(Request(URL, headers={"Cookie": cookie}), timeout=3)


def buyer() -> None:
    while not stop.is_set():
        try:
            with get_events() as reply:
                reply.read()
                outcome = "ok" if reply.status == 200 else f"http_{reply.status}"
        except HTTPError as exc:
            outcome = f"http_{exc.code}"
        except (URLError, TimeoutError, OSError):
            outcome = "transport"
        with lock:
            results[outcome] += 1
        time.sleep(0.02)


with get_events() as reply:
    assert reply.status == 200

with ThreadPoolExecutor(max_workers=12) as pool:
    futures = [pool.submit(buyer) for _ in range(12)]
    time.sleep(2)
    started = time.monotonic()
    try:
        rollout = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             "web/tools/rolling-update.ps1", "app-a", "app-b"],
            text=True, capture_output=True, timeout=180,
        )
        time.sleep(3)
    finally:
        stop.set()
    for future in futures:
        future.result(timeout=5)

duration = time.monotonic() - started
total = sum(results.values())
technical = sum(count for key, count in results.items() if key != "ok" and not key.startswith("http_4"))
summary = {"duration_s": round(duration, 2), "requests": total, "outcomes": dict(results),
           "technical_error_pct": round(100 * technical / total, 3) if total else None,
           "rollout_exit": rollout.returncode}
print(json.dumps(summary))
print(rollout.stdout[-1000:])
if rollout.returncode:
    print(rollout.stderr[-1000:])
assert rollout.returncode == 0, "rolling update failed"
assert total > 100, "insufficient traffic during the update"
assert technical / total <= 0.005, "technical errors exceeded 0.5%"
