from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.modules.auth.dependencies import Actor, Admin, reject_origin, unauthorized
from app.modules.auth.schemas import AccountRead, BindAccount, Credentials, TokenRead
from app.modules.auth.security import COOKIE_NAME
from app.modules.auth.service import AccountConflict, BadCredentials, create_account, login, revoke

router = APIRouter(prefix="/auth", tags=["Authentication"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]

LIMIT_SCRIPT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


async def throttle(request: Request, username: str):
    host = request.client.host if request.client else "unknown"
    def key(value: str) -> str:
        return "vaultforge:auth:limit:" + sha256(value.encode()).hexdigest()
    try:
        async with Redis.from_url(get_settings().events_redis_url, socket_connect_timeout=3, socket_timeout=3) as redis:
            ip_count = await redis.eval(LIMIT_SCRIPT, 1, key("ip:"+host), 60)
            user_count = await redis.eval(LIMIT_SCRIPT, 1, key("user:"+username), 300)
        if ip_count > 30 or user_count > 10:
            raise HTTPException(429, "Too many authentication attempts; try later", headers={"Retry-After":"300"})
    except (RedisError, OSError, TimeoutError):
        raise HTTPException(503, "Authentication rate limiter unavailable") from None


def set_cookie(response: Response, token: str, seconds: int):
    response.set_cookie(COOKIE_NAME, token, max_age=seconds, httponly=True,
                        secure=get_settings().auth_cookie_secure, samesite="strict", path="/api/v1")


@router.post("/register", response_model=AccountRead, status_code=201)
async def register(body: Credentials, request: Request, session: SessionDependency):
    reject_origin(request)
    if not get_settings().auth_allow_registration:
        raise HTTPException(403, "Registration is disabled")
    await throttle(request, body.username)
    try:
        return await create_account(session, body.username, body.password.get_secret_value())
    except AccountConflict:
        raise HTTPException(409, "Username already exists or reserved") from None


async def do_login(body: Credentials, request: Request, session: AsyncSession):
    await throttle(request, body.username)
    try:
        return await login(session, body.username, body.password.get_secret_value())
    except BadCredentials:
        raise unauthorized() from None


@router.post("/login", response_model=AccountRead)
async def browser_login(body: Credentials, request: Request, response: Response, session: SessionDependency):
    reject_origin(request)
    account, token, seconds = await do_login(body, request, session)
    set_cookie(response, token, seconds)
    return account


@router.post("/token", response_model=TokenRead)
async def api_token(body: Credentials, request: Request, session: SessionDependency):
    # CLI / Swagger bearer token; never sets a browser cookie.
    reject_origin(request, csrf=False)
    _, token, seconds = await do_login(body, request, session)
    return TokenRead(access_token=token, expires_in=seconds)


@router.get("/me", response_model=AccountRead)
async def me(actor: Actor):
    return actor


@router.post("/logout")
async def logout(actor: Actor, response: Response, session: SessionDependency):
    await revoke(session, actor)
    response.delete_cookie(COOKIE_NAME, path="/api/v1", secure=get_settings().auth_cookie_secure,
                           httponly=True, samesite="strict")
    return {"status":"logged_out"}


@router.post("/admin/accounts", response_model=AccountRead, status_code=201)
async def bind_account(body: BindAccount, actor: Admin, session: SessionDependency):
    try:
        # Granting admin is intentionally restricted to the host CLI.
        return await create_account(session, body.username, body.password.get_secret_value(), player_id=body.player_id)
    except AccountConflict as exc:
        raise HTTPException(409, str(exc)) from None
