import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Response

from app.config import get_settings

ACCESS_TOKEN_TTL = timedelta(minutes=15)
REFRESH_TOKEN_TTL = timedelta(days=7)
INVITE_TOKEN_TTL = timedelta(days=7)
JWT_ALGORITHM = "HS256"

REFRESH_COOKIE_NAME = "refresh_token"
REFRESH_COOKIE_PATH = "/api/auth/refresh"

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    # A hash of a random throwaway value, computed once with the same parameters
    # as real hashes. Nothing can ever verify against it.
    return _hasher.hash(secrets.token_urlsafe(32))


def verify_password_against_nothing(password: str) -> bool:
    """Do the same argon2 work as verify_password, then fail. Login calls this
    when the email matches no user, so an unknown email takes as long to reject
    as a wrong password and response timing doesn't reveal which emails exist."""
    verify_password(password, _dummy_password_hash())
    return False


class TokenError(Exception):
    pass


def _encode(payload: dict[str, Any], ttl: timedelta) -> str:
    now = datetime.now(UTC)
    # jti guarantees distinct tokens even when iat/exp round to the same second as
    # a prior token (HMAC is deterministic — same claims would otherwise produce
    # byte-identical tokens).
    full_payload = {**payload, "iat": now, "exp": now + ttl, "jti": secrets.token_hex(8)}
    return jwt.encode(full_payload, get_settings().jwt_secret_key, algorithm=JWT_ALGORITHM)


def create_access_token(*, user_id: UUID, firm_id: UUID, role: str) -> str:
    return _encode(
        {"sub": str(user_id), "firm_id": str(firm_id), "role": role, "type": "access"},
        ACCESS_TOKEN_TTL,
    )


def create_refresh_token(*, user_id: UUID, firm_id: UUID, token_version: int) -> str:
    # token_version is deliberately absent from access tokens: revocation only
    # ever checks it against a refresh token, so an access token minted before a
    # revocation keeps authenticating until its own 15-minute expiry regardless
    # (see CLAUDE.md's Auth section for why that's an accepted tradeoff, not a bug).
    return _encode(
        {
            "sub": str(user_id),
            "firm_id": str(firm_id),
            "token_version": token_version,
            "type": "refresh",
        },
        REFRESH_TOKEN_TTL,
    )


def decode_token(token: str, *, expected_type: Literal["access", "refresh"]) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret_key, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("invalid token") from exc
    if payload.get("type") != expected_type:
        raise TokenError(f"expected a {expected_type} token")
    return payload


def generate_invite_token() -> str:
    return secrets.token_urlsafe(32)


def hash_invite_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=get_settings().env == "production",
        samesite="lax",
        max_age=int(REFRESH_TOKEN_TTL.total_seconds()),
        path=REFRESH_COOKIE_PATH,
    )
