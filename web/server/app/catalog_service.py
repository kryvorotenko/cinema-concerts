"""Catalog use cases and public response mapping."""

from typing import Any

from . import catalog_repository
from .formats import iso, money
from .problems import Problem


def _category(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "performance_id": row["screening_id"],
        "name": row["name"],
        "capacity": row["capacity"],
        "available": row["available"],
        "price": money(row["price_minor"], row["currency"]),
        "sales_open": row["sales_open"],
    }


async def list_events() -> dict[str, Any]:
    rows = await catalog_repository.list_events()
    return {"items": [{
        "id": row["id"], "event_id": row["event_id"], "title": row["title"],
        "kind": row["kind"], "starts_at": iso(row["starts_at"]),
        "duration_min": row["duration_min"], "status": row["status"],
        "venue": {"id": row["venue_id"], "name": row["venue_name"],
                  "city": row["city"], "time_zone": row["time_zone"]},
    } for row in rows]}


async def list_categories(performance_id: str) -> dict[str, Any]:
    found, rows = await catalog_repository.list_categories(performance_id)
    if not found:
        raise Problem(404, "not-found", "Performance not found")
    return {"items": [_category(row) for row in rows]}


async def set_sales(category_id: str, open_: bool) -> dict[str, Any]:
    row = await catalog_repository.set_sales(category_id, open_)
    if row is None:
        raise Problem(404, "not-found", "Category not found")
    return _category(row)
