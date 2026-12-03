from typing import Annotated

from fastapi import APIRouter, Depends, Response

from . import config, db
from .auth import current_user

router = APIRouter(tags=["presence"])


async def register(connection_id, user_id):
    async with db.connection() as conn:
        await conn.execute(
            """
            INSERT INTO web_gateway_connections (connection_id, user_id, gateway, expires_at)
            VALUES (%s, %s, %s, clock_timestamp() + %s * interval '1 second')
            """, (connection_id, user_id, config.INSTANCE, config.WS_LEASE_SECONDS),
        )


async def remove(connection_id):
    async with db.connection() as conn:
        await conn.execute("DELETE FROM web_gateway_connections WHERE connection_id = %s", (connection_id,))


async def renew(conn, active):
    if not active:
        return set()
    cursor = await conn.execute(
        """
        UPDATE web_gateway_connections SET expires_at = clock_timestamp() + %s * interval '1 second'
        WHERE connection_id = ANY(%s) AND expires_at > clock_timestamp() RETURNING connection_id
        """, (config.WS_LEASE_SECONDS, [entry.id for entry in active]),
    )
    return {row["connection_id"] for row in await cursor.fetchall()}


async def routes(user_id):
    async with db.connection() as conn:
        cursor = await conn.execute(
            """
            SELECT gateway, count(*) AS connections FROM web_gateway_connections
            WHERE user_id = %s AND expires_at > clock_timestamp() GROUP BY gateway ORDER BY gateway
            """, (user_id,),
        )
        return await cursor.fetchall()


@router.get("/v1/me/presence")
async def presence(user: Annotated[dict, Depends(current_user)], response: Response):
    response.headers["Cache-Control"] = "no-store"
    gateways = await routes(user["id"])
    return {"online": bool(gateways), "connections": sum(row["connections"] for row in gateways), "gateways": gateways}
