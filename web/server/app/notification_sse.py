import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from . import config, db, notification_feed, sessions
from .auth import current_user, session_token
from .problems import Problem

router = APIRouter(tags=["notifications"])


@router.get("/v1/sse")
async def stream(
    request: Request,
    user: Annotated[dict, Depends(current_user)],
    token: Annotated[str, Depends(session_token)],
    after: notification_feed.Position = 0,
    last_event_id: Annotated[int | None, Header(ge=0, le=2**63 - 1)] = None,
):
    origin = request.headers.get("origin")
    if origin is not None and origin != config.CLIENT_ORIGIN:
        raise Problem(403, "origin-forbidden", "Origin is not allowed")
    cursor = last_event_id if last_event_id is not None else after
    await notification_feed.page(user["id"], cursor, 0)

    async def events():
        position = cursor
        idle = 0
        yield ": connected\n\n"
        while True:
            async with db.connection() as conn:
                if await sessions.user_of(conn, token) is None:
                    yield "event: session-ended\ndata: {}\n\n"
                    return
            try:
                items = await notification_feed.page(user["id"], position, 2**63 - 1)
            except Problem as exc:
                if exc.status != 410:
                    raise
                current = await notification_feed.snapshot(user["id"])
                position = current.position
                yield f"id: {position}\nevent: reset\ndata: {current.model_dump_json()}\n\n"
                continue
            if items:
                idle = 0
                for item in items:
                    position = item.position
                    yield f"id: {position}\nevent: notification\ndata: {item.model_dump_json()}\n\n"
                continue
            idle += 1
            if idle == 10:
                yield ": heartbeat\n\n"
                idle = 0
            await asyncio.sleep(1)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
