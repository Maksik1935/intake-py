import asyncio
import json
import secrets
from uuid import UUID

from pwdlib import PasswordHash
from redis.asyncio import Redis

SESSION_TTL = 30 * 60
COOKIE = "sid"

hasher = PasswordHash.recommended()
# Сравнение с фиктивным хешем выравнивает время ответа для неизвестного email.
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(24))
_hashing = asyncio.Semaphore(4)


async def hash_password(password: str) -> str:
    async with _hashing:
        return await asyncio.to_thread(hasher.hash, password)


async def verify_password(password: str, saved: str) -> bool:
    async with _hashing:
        return await asyncio.to_thread(hasher.verify, password, saved)


def session_key(sid: str) -> str:
    return f"session:{sid}"


async def create_session(
    redis: Redis, user_id: UUID | None = None, version: int = 0
) -> tuple[str, str]:
    sid, token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    data = {"user_id": str(user_id) if user_id else "", "csrf": token, "version": version}
    await redis.set(session_key(sid), json.dumps(data), ex=SESSION_TTL)
    return sid, token


async def read_session(redis: Redis, sid: str | None) -> dict | None:
    if not sid:
        return None
    raw = await redis.get(session_key(sid))
    return json.loads(raw) if raw else None
