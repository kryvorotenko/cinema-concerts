"""Authentication use cases independent of HTTP response handling."""

import asyncio
from typing import Any

from . import auth_repository
from .passwords import DUMMY_HASH, verify_password
from .problems import Problem


async def current_user(token: str) -> dict[str, Any] | None:
    return await auth_repository.user_of_session(token)


async def login(email: str, password: str) -> tuple[dict[str, Any], str]:
    user = await auth_repository.find_user(email)
    stored = user["password_hash"] if user else DUMMY_HASH
    valid = await asyncio.to_thread(verify_password, password, stored)
    if user is None or not valid:
        raise Problem(401, "invalid-credentials", "Invalid login or password")
    token = await auth_repository.create_session(user["id"])
    return user, token


async def logout(token: str) -> None:
    await auth_repository.delete_session(token)
