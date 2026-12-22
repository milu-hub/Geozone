from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.exceptions import PasswordTooWeak, Unauthorized
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)


def test_password_hash_and_verify():
    h = hash_password("Passw0rd123")
    assert h != "Passw0rd123"
    assert verify_password("Passw0rd123", h)
    assert not verify_password("wrong-pass1", h)


def test_password_policy():
    validate_password_strength("abc12345")
    for weak in ("short1", "allletters", "12345678", "Ab1"):
        with pytest.raises(PasswordTooWeak):
            validate_password_strength(weak)


def test_access_token_roundtrip():
    token = create_access_token("user-1")
    payload = decode_access_token(token)
    assert payload["sub"] == "user-1"
    assert payload["type"] == "access"
    assert payload["jti"]


def test_access_token_expired_rejected():
    token = create_access_token("user-1", expires_delta=timedelta(seconds=-5))
    with pytest.raises(Unauthorized):
        decode_access_token(token)


def test_access_token_wrong_type_rejected():
    settings = get_settings()
    forged = jwt.encode(
        {
            "sub": "u1",
            "jti": "j1",
            "type": "refresh",
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(Unauthorized):
        decode_access_token(forged)


def test_access_token_tampered_rejected():
    token = create_access_token("user-1")
    with pytest.raises(Unauthorized):
        decode_access_token(token + "x")


def test_refresh_token_generation():
    raw, hashed = generate_refresh_token()
    assert raw.startswith("rt_")
    assert len(raw) > 40
    assert hashed == hash_token(raw)
    assert len(hashed) == 64
