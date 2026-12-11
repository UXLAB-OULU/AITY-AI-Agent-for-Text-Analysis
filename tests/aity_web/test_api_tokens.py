"""Login tokens: HS256 pinned, required claims, issuer, expiry and the 30 s leeway."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest

from aity_web.api.tokens import (
    ISSUER,
    LEEWAY,
    TOKEN_TTL,
    TokenError,
    create_token,
    decode_token,
)

SECRET = os.urandom(64)  # long enough that HS512 forgeries raise no key-length warning


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _claims(**override) -> dict:
    iat = int(_now().timestamp())
    claims = {"sub": str(uuid4()), "iat": iat, "exp": iat + 3600, "iss": ISSUER}
    claims.update(override)
    return {k: v for k, v in claims.items() if v is not None}


def test_round_trip_and_exact_claims():
    uid = uuid4()
    moment = datetime(2026, 12, 3, 10, 0, 0, 900_000, tzinfo=timezone.utc)
    token = create_token(uid, SECRET, now=moment)
    raw = jwt.decode(token, options={"verify_signature": False})
    assert set(raw) == {"sub", "iat", "exp", "iss"}  # no jti, nothing else
    assert raw["sub"] == str(uid) and raw["iss"] == "aity"
    assert raw["iat"] == moment.timestamp()  # the fraction is kept
    assert raw["exp"] - raw["iat"] == 7 * 24 * 3600
    assert jwt.get_unverified_header(token)["alg"] == "HS256"


def test_sub_second_iat_survives_the_round_trip():
    moment = (_now() - timedelta(seconds=2)).replace(microsecond=123_456)
    claims = decode_token(create_token(uuid4(), SECRET, now=moment), SECRET)
    assert claims.issued_at == moment  # not truncated: logout compares against it exactly


def test_integer_iat_from_older_tokens_is_still_accepted():
    token = jwt.encode(_claims(), SECRET, algorithm="HS256")
    assert decode_token(token, SECRET).issued_at.microsecond == 0


def test_decode_returns_claims():
    uid = uuid4()
    claims = decode_token(create_token(uid, SECRET), SECRET)
    assert claims.user_id == uid
    assert claims.expires_at - claims.issued_at == TOKEN_TTL
    assert claims.issued_at.tzinfo is timezone.utc


def test_expired_within_leeway_is_accepted_beyond_is_rejected():
    almost = _now() - TOKEN_TTL - LEEWAY + timedelta(seconds=10)
    decode_token(create_token(uuid4(), SECRET, now=almost), SECRET)
    expired = _now() - TOKEN_TTL - LEEWAY - timedelta(seconds=10)
    with pytest.raises(TokenError):
        decode_token(create_token(uuid4(), SECRET, now=expired), SECRET)


def test_issued_in_the_future_beyond_leeway_is_rejected():
    decode_token(create_token(uuid4(), SECRET, now=_now() + timedelta(seconds=20)), SECRET)
    with pytest.raises(TokenError):
        decode_token(create_token(uuid4(), SECRET, now=_now() + timedelta(minutes=5)), SECRET)


def test_wrong_secret_is_rejected():
    with pytest.raises(TokenError):
        decode_token(create_token(uuid4(), SECRET), os.urandom(32))


@pytest.mark.parametrize("alg", ["HS384", "HS512"])
def test_other_algorithms_are_rejected_even_with_the_right_secret(alg):
    with pytest.raises(TokenError):
        decode_token(jwt.encode(_claims(), SECRET, algorithm=alg), SECRET)


def test_unsigned_token_is_rejected():
    token = jwt.encode(_claims(), None, algorithm="none")
    with pytest.raises(TokenError):
        decode_token(token, SECRET)


@pytest.mark.parametrize("missing", ["sub", "iat", "exp", "iss"])
def test_every_claim_is_required(missing):
    token = jwt.encode(_claims(**{missing: None}), SECRET, algorithm="HS256")
    with pytest.raises(TokenError):
        decode_token(token, SECRET)


@pytest.mark.parametrize(
    "override",
    [{"iss": "someone-else"}, {"sub": "not-a-uuid"}, {"sub": 12345}, {"iat": "yesterday"}],
)
def test_bad_claim_values_are_rejected(override):
    token = jwt.encode(_claims(**override), SECRET, algorithm="HS256")
    with pytest.raises(TokenError):
        decode_token(token, SECRET)


@pytest.mark.parametrize("token", ["", "garbage", "a.b.c", "e30.e30."])
def test_malformed_tokens_are_rejected(token):
    with pytest.raises(TokenError):
        decode_token(token, SECRET)


def test_error_message_never_contains_the_token():
    token = create_token(uuid4(), SECRET)
    with pytest.raises(TokenError) as info:
        decode_token(token, os.urandom(32))
    assert token not in str(info.value)
