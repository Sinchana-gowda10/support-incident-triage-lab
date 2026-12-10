"""Minimal signed bearer tokens (HMAC-SHA256) for the fictional client firms."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from . import config, faults
from .errors import ApiError


@dataclass
class Principal:
    client_id: str
    firm_id: str
    role: str
    exp: int


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload_b64: str) -> str:
    mac = hmac.new(config.TOKEN_SIGNING_KEY.encode(), payload_b64.encode(), hashlib.sha256)
    return _b64e(mac.digest())


def issue_token(client_id: str, client_secret: str, expires_in: int | None = None) -> dict:
    entry = config.CLIENTS.get(client_id)
    if not entry or not hmac.compare_digest(entry[0], client_secret or ""):
        raise ApiError(401, "AUTH_INVALID_CLIENT", "Unknown client_id or wrong client_secret")
    ttl = config.TOKEN_TTL_SECONDS if expires_in is None else max(1, min(int(expires_in), 86400))
    now = int(time.time())
    payload = {"sub": client_id, "firm_id": entry[1], "role": entry[2], "iat": now, "exp": now + ttl}
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    return {
        "access_token": f"{body}.{_sign(body)}",
        "token_type": "Bearer",
        "expires_in": ttl,
        "firm_id": entry[1],
        "role": entry[2],
    }


def parse_authorization(header: str | None) -> Principal:
    if not header:
        raise ApiError(401, "AUTH_MISSING", "Authorization header is missing")
    scheme, _, token = header.strip().partition(" ")
    if faults.is_active("INC-001"):
        scheme_ok = scheme == "Bearer"  # defect: RFC 7235 schemes are case-insensitive
    else:
        scheme_ok = scheme.lower() == "bearer"
    if not scheme_ok:
        raise ApiError(401, "AUTH_INVALID_SCHEME", "Authorization scheme must be Bearer")
    token = token.strip()
    if token.count(".") != 1:
        raise ApiError(401, "AUTH_INVALID_TOKEN", "Malformed bearer token")
    body, sig = token.split(".")
    if not hmac.compare_digest(_sign(body), sig):
        raise ApiError(401, "AUTH_INVALID_TOKEN", "Token signature check failed")
    try:
        payload = json.loads(_b64d(body))
    except ValueError as exc:
        raise ApiError(401, "AUTH_INVALID_TOKEN", "Token payload unreadable") from exc
    if int(payload.get("exp", 0)) <= int(time.time()):
        raise ApiError(401, "AUTH_EXPIRED", "Token has expired")
    return Principal(payload["sub"], payload["firm_id"], payload["role"], int(payload["exp"]))
