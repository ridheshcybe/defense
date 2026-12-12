"""HMAC-signed bearer tokens + role checks.

Token = base64url(json payload) + "." + base64url(HMAC-SHA256(payload)).
Secret comes from SENTINEL_SECRET; if unset a random per-process secret is used
(tokens then die on restart, which is fine for dev).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from fastapi import Depends, Request

from api.errors import ApiError
from api.schemas import Role, User

TOKEN_TTL_S = 8 * 3600
_SECRET = os.environ.get("SENTINEL_SECRET", "").encode() or secrets.token_bytes(32)


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(user: User, ttl_s: int = TOKEN_TTL_S) -> str:
    payload = _b64(json.dumps({"sub": user.id, "role": user.role, "exp": int(time.time()) + ttl_s}).encode())
    sig = _b64(hmac.new(_SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_token(token: str) -> dict | None:
    try:
        payload, sig = token.split(".")
    except ValueError:
        return None
    expected = _b64(hmac.new(_SECRET, payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if data.get("exp", 0) < time.time():
        return None
    return data


def user_from_token(request: Request, token: str | None) -> User:
    if not token:
        raise ApiError(401, "unauthenticated", "Missing bearer token")
    data = verify_token(token)
    if data is None:
        raise ApiError(401, "invalid_token", "Token is invalid or expired")
    user = request.app.state.store.users.get(data["sub"])
    if user is None:
        raise ApiError(401, "invalid_token", "User no longer exists")
    return user


def current_user(request: Request) -> User:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else None
    user = user_from_token(request, token)
    request.state.user = user
    return user


def require_roles(*roles: Role):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise ApiError(403, "forbidden", f"Role '{user.role}' cannot do this")
        return user

    return dep
