"""User and session persistence for authentication."""

from typing import Any

from . import db, sessions


async def find_user(email: str) -> dict[str, Any] | None:
    async with db.connection() as conn:
        cursor = await conn.execute(
            "SELECT id, email, display_name, role, password_hash FROM users WHERE lower(email) = lower(%s)",
            (email,),
        )
        return await cursor.fetchone()


async def user_of_session(token: str) -> dict[str, Any] | None:
    async with db.connection() as conn:
        return await sessions.user_of(conn, token)


async def create_session(user_id: str) -> str:
    async with db.connection() as conn, conn.transaction():
        token, _ = await sessions.create(conn, user_id)
        return token


async def delete_session(token: str) -> None:
    async with db.connection() as conn:
        await sessions.delete(conn, token)
