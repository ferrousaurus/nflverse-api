"""API error types mapped onto HTTP status codes."""

from __future__ import annotations

from fastapi import HTTPException

__all__ = [
    "BadRequestError",
    "NotFoundError",
    "ServiceUnavailableError",
    "UpstreamDataError",
]


class BadRequestError(HTTPException):
    """Semantic misuse of the API (bad season, unknown filter, bad game_id)."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=400, detail=detail)


class NotFoundError(HTTPException):
    """A requested resource (team, player, game) does not exist."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=404, detail=detail)


class UpstreamDataError(HTTPException):
    """nflverse/nflreadpy failed to fetch or parse the upstream data."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=502, detail=f"Upstream nflverse error: {detail}")


class ServiceUnavailableError(HTTPException):
    """A hard dependency (Redis) is unavailable and bypass is disabled."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=503, detail=detail)
