from uuid import uuid4

from fastapi import HTTPException
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.auth.local_store import LocalStore

redis = Redis.from_url(
    settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2,
) if settings.enable_redis else LocalStore()
ROTATE = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
return 1
"""


def key(session_id: str) -> str:
    return f"seg:auth:session:{session_id}"


def ttl() -> int:
    return settings.refresh_token_expire_days * 86400


async def create_session() -> tuple[str, str]:
    session_id, refresh_id = uuid4().hex, uuid4().hex
    try:
        await redis.set(key(session_id), refresh_id, ex=ttl())
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Session service unavailable") from exc
    return session_id, refresh_id


async def rotate_session(session_id: str, refresh_id: str) -> str:
    replacement = uuid4().hex
    try:
        if isinstance(redis, LocalStore):
            accepted = await redis.rotate(key(session_id), refresh_id, replacement, ttl())
        else:
            accepted = await redis.eval(ROTATE, 1, key(session_id), refresh_id, replacement, ttl())
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Session service unavailable") from exc
    if accepted != 1:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    return replacement


async def revoke_session(session_id: str) -> None:
    try:
        await redis.delete(key(session_id))
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Session service unavailable") from exc


async def session_exists(session_id: str) -> bool:
    try:
        return bool(await redis.exists(key(session_id)))
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Session service unavailable") from exc
