"""Bearer-token authentication for every endpoint that wraps nflreadpy.

Keys are configured via the ``NFLVERSE_API_KEY`` / ``NFLVERSE_API_KEYS``
environment variables (comma-separated for multiple keys). Requests must send

    Authorization: Bearer <key>

The check fails closed: with no keys configured, all protected endpoints
answer 401.
"""

from __future__ import annotations

import hmac

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings

__all__ = ["bearer_scheme", "require_api_key"]

_WWW_AUTHENTICATE = {"WWW-Authenticate": "Bearer"}

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="API key configured on the server (NFLVERSE_API_KEY / NFLVERSE_API_KEYS).",
)


def require_api_key(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    """FastAPI dependency enforcing `Authorization: Bearer <key>`."""
    keys = get_settings().accepted_api_keys
    if not keys:
        raise HTTPException(
            status_code=401,
            detail="The server has no API keys configured. Set NFLVERSE_API_KEY(S) and restart.",
            headers=_WWW_AUTHENTICATE,
        )
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="Missing credentials. Send 'Authorization: Bearer <key>'.",
            headers=_WWW_AUTHENTICATE,
        )
    if not any(hmac.compare_digest(key.encode(), credentials.credentials.encode()) for key in keys):
        raise HTTPException(
            status_code=401,
            detail="Invalid API key.",
            headers=_WWW_AUTHENTICATE,
        )
    return credentials.credentials
