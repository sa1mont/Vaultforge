from datetime import datetime, timedelta, timezone
from uuid import UUID
from functools import lru_cache
import jwt
from pwdlib import PasswordHash

ISSUER = "vaultforge"
AUDIENCE = "vaultforge-api"
COOKIE_NAME = "vf_session"
CSRF_HEADER = "X-Vaultforge-CSRF"
hasher = PasswordHash.recommended()


class InvalidToken(Exception):
    pass


def validate_secret(secret: str | None) -> str:
    if not secret or len(secret) < 48 or secret.startswith("replace_"):
        raise RuntimeError("Set AUTH_JWT_SECRET to a generated random secret (at least 48 characters)")
    return secret


def hash_password(password: str) -> str:
    return hasher.hash(password)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    return hash_password("invalid-dummy-password-not-a-user")


def verify_password(password: str, digest: str | None) -> bool:
    valid = hasher.verify(password, digest if digest else dummy_hash())
    return digest is not None and valid


def issue_token(account_id: UUID, session_id: UUID, secret: str, now: datetime, expires_at: datetime) -> str:
    return jwt.encode({
        "iss": ISSUER, "aud": AUDIENCE, "sub": str(account_id), "sid": str(session_id),
        "iat": now, "nbf": now, "exp": expires_at, "typ": "access",
    }, validate_secret(secret), algorithm="HS256")


def decode_token(token: str, secret: str) -> tuple[UUID, UUID]:
    if not token or len(token) > 4096:
        raise InvalidToken()
    try:
        data = jwt.decode(token, validate_secret(secret), algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
                          options={"require": ["iss", "aud", "sub", "sid", "iat", "nbf", "exp", "typ"]})
        if data["typ"] != "access":
            raise InvalidToken()
        return UUID(data["sub"]), UUID(data["sid"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError, KeyError):
        raise InvalidToken() from None


def origin_allowed(origin: str | None, allowed: set[str], *, required: bool = False) -> bool:
    return (not required if origin is None else origin in allowed)
