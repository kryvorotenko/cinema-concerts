"""HTTP routes for bounded scan admission and sector state."""

from urllib.parse import quote

from fastapi import APIRouter, Depends, Response

from . import auth, scan_service
from .scan_service import AdmissionResult, ScanInput

router = APIRouter(prefix="/v1", dependencies=[Depends(auth.require_token)])
internal_router = APIRouter(prefix="/internal", dependencies=[Depends(auth.require_receiver_token)], include_in_schema=False)
runtime = scan_service.runtime


@internal_router.post("/admission")
async def accept_ray_result(payload: AdmissionResult):
    return await scan_service.accept_ray_result(payload)


@router.post("/scans", status_code=202)
async def submit_scan(payload: ScanInput, response: Response):
    result = await scan_service.submit_scan(payload)
    response.headers["Location"] = f"/v1/scans/{quote(payload.scan_id, safe='')}"
    return result


@router.get("/scans/{scan_id}")
async def get_scan(scan_id: str):
    return await scan_service.get_scan(scan_id)


@router.get("/sector/{sector_id}")
async def get_sector(sector_id: str):
    return await scan_service.get_sector(sector_id)


@router.get("/performances")
async def list_performances():
    return {"items": await scan_service.list_performances()}


@router.get("/sectors")
async def list_sectors():
    return {"items": await scan_service.list_sectors()}
