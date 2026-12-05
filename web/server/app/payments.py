from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, ConfigDict

from . import payment_service
from .auth import current_user
from .problems import Problem

router = APIRouter(tags=["payments"])
User = Annotated[dict[str, Any], Depends(current_user)]
RETRY_AFTER = "2"


class PaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Operation(BaseModel):
    id: str
    status: Literal["pending", "running", "succeeded", "failed"]
    version: int
    result: dict[str, Any] | None = None


@router.post("/v1/holds/{id}/payments", status_code=202)
async def start_payment(
    id: str,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header()] = None,
    body: PaymentRequest | None = None,
) -> Operation:
    if not idempotency_key or not idempotency_key.strip():
        raise Problem(400, "idempotency-key-required", "Idempotency-Key is required")
    if len(idempotency_key) > 200:
        raise Problem(400, "invalid-idempotency-key", "Idempotency-Key must be at most 200 characters")
    try:
        operation_id = await payment_service.create_payment(id, user["id"], idempotency_key)
    except payment_service.IdempotencyConflict as exc:
        raise Problem(422, "idempotency-mismatch", str(exc)) from exc
    except ValueError as exc:
        raise Problem(409, "payment-unavailable", str(exc)) from exc
    except LookupError as exc:
        raise Problem(404, "not-found", str(exc)) from exc
    response.headers["Location"] = f"/v1/operations/{operation_id}"
    response.headers["Retry-After"] = RETRY_AFTER
    response.headers["Cache-Control"] = "no-store"
    return Operation(id=operation_id, status="pending", version=1)


@router.get("/v1/operations/{op}")
async def get_operation(op: str, response: Response, user: User) -> Operation:
    operation = await payment_service.get_operation(op, user["id"])
    if operation is None:
        raise Problem(404, "not-found", "Operation not found")
    if operation["status"] in ("pending", "running"):
        response.headers["Retry-After"] = RETRY_AFTER
    response.headers["Cache-Control"] = "no-store"
    return Operation.model_validate(operation)
