"""HTTP routes for the C01 Spark batch report."""

from fastapi import APIRouter, Depends, Response

from . import reports_service
from .auth import require_token

router = APIRouter(prefix="/v1/reports/main", dependencies=[Depends(require_token)])


@router.post("/refresh", status_code=202)
def refresh_report(response: Response) -> dict:
    result = reports_service.refresh_report()
    response.headers["Location"] = "/v1/reports/main"
    return result


@router.get("")
def get_report() -> dict:
    return reports_service.get_report()


@router.get("/published")
def get_published_report() -> dict:
    return reports_service.get_published_report()


@router.get("/reference")
def get_reference() -> dict:
    return reports_service.get_reference()
