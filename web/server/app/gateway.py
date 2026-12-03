import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from aiokafka.structs import ConsumerRecord
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from . import (broker, config, db, gateway_registry, metrics, middleware, notification_feed, notification_sse,
               problems, service, telemetry, ws_tickets)
from .jsonlog import log

BUFFER_SIZE = 32
SEND_TIMEOUT = 5
SESSION_CHECK_INTERVAL = 1


class Connection:
    def __init__(self, socket: WebSocket, session_hash: str, user_id: str, position: int) -> None:
        self.socket = socket
        self.id = uuid4()
        self.session_hash = session_hash
        self.user_id = user_id
        self.position = position
        self.offered = position
        self.pending: asyncio.Queue[int] = asyncio.Queue(maxsize=BUFFER_SIZE)
        self.closed = asyncio.Event()
        self.close_code = 1000

    def close(self, code: int) -> None:
        if not self.closed.is_set():
            self.close_code = code
            self.closed.set()

    def offer(self, position: int) -> None:
        if position <= self.offered or self.closed.is_set():
            return
        try:
            self.pending.put_nowait(position)
            self.offered = position
        except asyncio.QueueFull:
            self.close(1013)

    async def send(self, message: dict) -> None:
        try:
            await asyncio.wait_for(self.socket.send_json(message), timeout=SEND_TIMEOUT)
        except TimeoutError:
            self.close(1013)
            raise

    async def send_notifications(self) -> None:
        await self.send({"type": "hello", "gateway": config.INSTANCE})
        self.offer(await notification_feed.head(self.user_id))
        while not self.closed.is_set():
            through = await self.pending.get()
            while self.position < through and not self.closed.is_set():
                try:
                    items = await notification_feed.page(self.user_id, self.position, through)
                except problems.Problem as exc:
                    if exc.status != 410:
                        raise
                    self.close(1013)
                    return
                if not items:
                    break
                for item in items:
                    if self.closed.is_set():
                        return
                    await self.send({"type": "notification", **item.model_dump(mode="json")})
                    self.position = item.position

    async def receive(self) -> None:
        while (await self.socket.receive())["type"] != "websocket.disconnect":
            pass


connections: dict[str, set[Connection]] = {}


async def on_message(record: ConsumerRecord) -> None:
    try:
        event = json.loads(record.value)
        user_id = record.key.decode()
        position = event["payload"]["sequence_id"]
    except (AttributeError, KeyError, TypeError, ValueError):
        log("gateway.invalid_notification", partition=record.partition, offset=record.offset)
        return
    if type(position) is not int or not 0 < position < 2**63 or user_id != event.get("aggregate_id"):
        return
    if user_id not in connections or not any(row["gateway"] == config.INSTANCE for row in await gateway_registry.routes(user_id)):
        return
    for connection in connections.get(user_id, ()):
        connection.offer(position)


async def _read_forever(topic: str, group_id: str) -> None:
    while True:
        try:
            await broker.consume(topic, group_id, on_message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log("gateway.reader_error", error=type(exc).__name__)
            await asyncio.sleep(2)


async def _watch_sessions() -> None:
    while True:
        await asyncio.sleep(SESSION_CHECK_INTERVAL)
        active = {connection for group in connections.values() for connection in group}
        if not active:
            continue
        try:
            async with db.connection() as conn:
                cursor = await conn.execute(
                    "SELECT token_hash FROM sessions WHERE token_hash = ANY(%s) AND expires_at > clock_timestamp()",
                    (list({connection.session_hash for connection in active}),),
                )
                valid = {row["token_hash"] for row in await cursor.fetchall()}
                renewed = await gateway_registry.renew(conn, [connection for connection in active
                                                            if connection.session_hash in valid and not connection.closed.is_set()])
        except (psycopg.Error, OSError) as exc:
            log("gateway.session_check_error", error=type(exc).__name__)
            for connection in active:
                connection.close(1011)
            continue
        for connection in active:
            if connection.session_hash not in valid:
                connection.close(1008)
            elif connection.id not in renewed:
                connection.close(1013)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.open_pool(size=4)
    tasks = [
        asyncio.create_task(_read_forever(config.TOPIC_NOTIFICATIONS, config.GROUP_ID)),
        asyncio.create_task(_watch_sessions()),
    ]
    log("gateway.started")
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await db.close_pool()
        log("gateway.stopped")


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[config.CLIENT_ORIGIN], allow_credentials=True,
                   allow_methods=["GET"], allow_headers=["Last-Event-ID"])
middleware.install(app)
problems.install(app)
app.include_router(service.router)
app.include_router(metrics.router)
app.include_router(notification_sse.router)
telemetry.install(app)


@app.websocket("/v1/ws")
async def notifications(socket: WebSocket) -> None:
    ticket = socket.query_params.get("ticket", "")
    if socket.headers.get("origin") != config.CLIENT_ORIGIN or len(ticket) != 43:
        await socket.close(code=1008)
        return
    session = await ws_tickets.consume(ticket)
    if session is None:
        await socket.close(code=1008)
        return

    user_id = session["user_id"]
    position = await notification_feed.head(user_id)
    connection = Connection(socket, session["session_hash"], user_id, position)
    group = None
    tasks = []
    try:
        await gateway_registry.register(connection.id, user_id)
        group = connections.setdefault(user_id, set())
        group.add(connection)
        await socket.accept()
        log("ws.opened", user_id=user_id)
        reader = asyncio.create_task(connection.receive())
        writer = asyncio.create_task(connection.send_notifications())
        closer = asyncio.create_task(connection.closed.wait())
        tasks = [reader, writer, closer]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if writer in done:
            with contextlib.suppress(TimeoutError, WebSocketDisconnect):
                writer.result()
        if reader not in done:
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
            with contextlib.suppress(RuntimeError, TimeoutError, WebSocketDisconnect):
                await asyncio.wait_for(socket.close(code=connection.close_code), timeout=SEND_TIMEOUT)
    except (psycopg.Error, OSError, RuntimeError) as exc:
        log("ws.error", error=type(exc).__name__)
        with contextlib.suppress(RuntimeError, TimeoutError, WebSocketDisconnect):
            await asyncio.wait_for(socket.close(code=1011), timeout=SEND_TIMEOUT)
    finally:
        if group is not None:
            group.remove(connection)
            if not group:
                del connections[user_id]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await gateway_registry.remove(connection.id)
        except (psycopg.Error, OSError) as exc:
            log("gateway.registry_remove_error", error=type(exc).__name__)
        log("ws.closed", user_id=user_id, code=connection.close_code)
