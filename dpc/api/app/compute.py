"""DPC LR2: CPU work in child processes, never in the API event loop."""

import asyncio
import math
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .auth import require_token
from .numerics import T, partial, reference, split
from .problems import Problem

MAX_N = 20_000_000

router = APIRouter(prefix="/v1", dependencies=[Depends(require_token)])


class ComputeInput(BaseModel):
    model_config = ConfigDict(strict=True)

    a: float = Field(ge=0, le=T)
    b: float = Field(gt=0, le=T)
    n: int = Field(ge=1, le=MAX_N)
    workers: int = Field(ge=1, le=4)
    method: str
    order: int
    chunks_per_worker: int = Field(default=1, ge=1, le=16)
    sum_mode: str = "local"

    @model_validator(mode="after")
    def valid_method(self):
        if not (math.isfinite(self.a) and math.isfinite(self.b) and self.a < self.b):
            raise ValueError("require finite 0 <= a < b <= 90")
        if (self.method, self.order) not in (("midpoint", 2), ("simpson", 4)):
            raise ValueError("method/order must be midpoint/2 or simpson/4")
        if self.n < self.workers * self.chunks_per_worker:
            raise ValueError("n must be at least workers * chunks_per_worker")
        if self.sum_mode not in ("none", "lock", "local"):
            raise ValueError("sum_mode must be none, lock or local")
        if self.sum_mode != "local" and self.chunks_per_worker != 1:
            raise ValueError("shared sum modes require one chunk per worker")
        return self


def _shared_partial(a, width, lo, hi, method, mode, shared, lock, barrier):
    value = partial(a, width, lo, hi, method)
    if mode == "none":
        old = shared.value
        barrier.wait(timeout=30)
        shared.value = old + value
    else:
        with lock:
            shared.value += value


def calculate(a: float, b: float, n: int, workers: int, method: str,
              chunks_per_worker: int = 1, sum_mode: str = "local") -> dict[str, float | int | str]:
    """Wall time includes pool creation, dispatch, transfer, reduction, and teardown."""
    started = time.perf_counter()
    width = (b - a) / n
    context = get_context("spawn")
    intervals = split(n, workers * chunks_per_worker)
    if sum_mode == "local":
        with ProcessPoolExecutor(max_workers=workers, mp_context=context) as pool:
            futures = [pool.submit(partial, a, width, lo, hi, method) for lo, hi in intervals]
            parts = [future.result() for future in futures]
        value = math.fsum(parts)
    else:
        shared = context.Value("d", 0.0, lock=False)
        lock = context.Lock()
        barrier = context.Barrier(workers)
        processes = [context.Process(target=_shared_partial,
                    args=(a, width, lo, hi, method, sum_mode, shared, lock, barrier))
                    for lo, hi in intervals]
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=60)
            if process.is_alive():
                process.terminate()
                process.join()
                raise RuntimeError("compute worker timed out")
            if process.exitcode != 0:
                raise RuntimeError(f"compute worker exited {process.exitcode}")
        value = shared.value
    target = reference(a, b)
    elapsed = time.perf_counter() - started
    return {
        "value": value, "reference": target, "error": abs(value - target),
        "time_s": elapsed, "wall_s": elapsed, "workers": workers,
        "method": method, "order": 2 if method == "midpoint" else 4,
        "n": n, "chunks_per_worker": chunks_per_worker, "sum_mode": sum_mode,
    }


@router.post("/compute")
async def compute(payload: ComputeInput):
    try:
        return await asyncio.to_thread(
            calculate, payload.a, payload.b, payload.n, payload.workers,
            payload.method, payload.chunks_per_worker, payload.sum_mode,
        )
    except (OSError, RuntimeError) as exc:
        raise Problem(503, "compute-unavailable", "Compute pool unavailable", error_class=type(exc).__name__) from exc
