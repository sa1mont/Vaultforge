from datetime import datetime, timedelta, timezone
from uuid import uuid4
import jwt
import pytest

from app.modules.auth.security import issue_token, decode_token, InvalidToken, validate_secret, hash_password, verify_password, origin_allowed

SECRET = "test-only-signing-key-not-for-production-0123456789-abcdefghijklmnopqrstuvwxyz"


def test_argon2id_and_password_check():
    hashed = hash_password("correct password 123")
    assert hashed.startswith("$argon2id$")
    assert verify_password("correct password 123", hashed)
    assert not verify_password("wrong password", hashed)
    assert not verify_password("any password", None)


def test_jwt_valid_and_tampering():
    user, sid = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    token = issue_token(user, sid, SECRET, now, now + timedelta(minutes=5))
    assert decode_token(token, SECRET) == (user, sid)
    with pytest.raises(InvalidToken):
        decode_token(token, SECRET + "another")
    with pytest.raises(InvalidToken):
        decode_token(token + "x", SECRET)


def test_expiry_and_audience_and_alg_none():
    now = datetime.now(timezone.utc)
    with pytest.raises(InvalidToken):
        decode_token(issue_token(uuid4(), uuid4(), SECRET, now-timedelta(hours=1), now-timedelta(seconds=1)), SECRET)
    data={"iss":"vaultforge","aud":"wrong","sub":str(uuid4()),"sid":str(uuid4()),"iat":now,"nbf":now,"exp":now+timedelta(minutes=5),"typ":"access"}
    with pytest.raises(InvalidToken):
        decode_token(jwt.encode(data, SECRET, algorithm="HS256"), SECRET)
    data["aud"]="vaultforge-api"
    with pytest.raises(InvalidToken):
        decode_token(jwt.encode(data, key="", algorithm="none"), SECRET)


def test_secret_and_origin_fail_closed():
    for bad in (None,"short","replace_"+("a"*80)):
        with pytest.raises(RuntimeError):
            validate_secret(bad)
    allowed={"http://127.0.0.1:8080"}
    assert origin_allowed("http://127.0.0.1:8080",allowed,required=True)
    assert not origin_allowed("http://127.0.0.1:8080.evil.test",allowed)
    assert not origin_allowed(None,allowed,required=True)
