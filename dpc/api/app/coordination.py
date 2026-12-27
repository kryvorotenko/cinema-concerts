"""HTTP and internal routes for fenced waitlist assignment."""

from fastapi import APIRouter, Depends

from . import auth, coordination_service
from .coordination_service import AssignInput, RegisterInput, ReserveInput, WaitlistInput

router = APIRouter(prefix="/v1", dependencies=[Depends(auth.require_token)])
coordinator_router = APIRouter(prefix="/internal/coordinator", dependencies=[Depends(auth.require_coordinator_token)], include_in_schema=False)
web_router = APIRouter(prefix="/internal/waitlist", dependencies=[Depends(auth.require_web_reserve_token)], include_in_schema=False)


@router.post("/waitlist", status_code=201)
async def join_waitlist(payload: WaitlistInput):
    return await coordination_service.join_waitlist(payload)


@router.get("/waitlist")
async def list_waitlist():
    return {"items": await coordination_service.list_waitlist()}


@router.get("/buyers")
async def list_buyers():
    return {"items": await coordination_service.list_buyers()}


@web_router.post("/reserves", status_code=201)
async def receive_web_reserve(payload: ReserveInput):
    return await coordination_service.receive_web_reserve(payload)


@web_router.get("/assignments/{web_reserve_id}")
async def assignment_for_web(web_reserve_id: str):
    return await coordination_service.assignment_for_web(web_reserve_id)


@coordinator_router.post("/register")
async def register(payload: RegisterInput):
    return await coordination_service.register(payload)


@coordinator_router.get("/next")
async def next_assignment():
    return await coordination_service.next_assignment()


@coordinator_router.post("/assign")
async def assign(payload: AssignInput):
    return await coordination_service.assign(payload)


@router.get("/coordinator")
async def coordinator_status():
    return await coordination_service.coordinator_status()


@router.get("/history")
async def history():
    return await coordination_service.history()
