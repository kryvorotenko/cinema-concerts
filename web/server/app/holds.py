"""HTTP routes for booking holds; transactional rules live in hold_service."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse

from . import hold_service, idempotency
from .auth import current_user
from .hold_service import HoldCreate, HoldPatch

router = APIRouter(tags=["holds"])


@router.post("/v1/holds", status_code=201)
async def create_hold(
    body: HoldCreate,
    user: Annotated[dict[str, Any], Depends(current_user)],
    key: Annotated[str, Depends(idempotency.key_header)],
) -> Response:
    result = await hold_service.create_hold(body, user, key)
    return JSONResponse(result.body, status_code=result.status_code, headers=result.headers)


@router.get("/v1/holds")
async def list_holds(
    user: Annotated[dict[str, Any], Depends(current_user)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
) -> dict[str, Any]:
    return await hold_service.list_holds(user, limit, cursor)


@router.patch("/v1/holds/{hold_id}")
async def update_hold(
    hold_id: str, body: HoldPatch, response: Response, user: Annotated[dict[str, Any], Depends(current_user)]
) -> dict[str, Any]:
    view, version = await hold_service.update_hold(hold_id, body, user)
    response.headers["ETag"] = f'"{version}"'
    return view


@router.get("/v1/holds/{hold_id}")
async def get_hold(
    hold_id: str, response: Response, user: Annotated[dict[str, Any], Depends(current_user)]
) -> dict[str, Any]:
    view, version = await hold_service.get_hold(hold_id, user)
    response.headers["ETag"] = f'"{version}"'
    return view


sweep_forever = hold_service.sweep_forever
