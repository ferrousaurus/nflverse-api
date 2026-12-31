"""Run the API directly: `uv run python -m nflverse_api`."""

from __future__ import annotations

import os

import uvicorn


def main() -> None:
    uvicorn.run(
        "nflverse_api.main:app",
        host=os.environ.get("NFLVERSE_API_HOST", "127.0.0.1"),
        port=int(os.environ.get("NFLVERSE_API_PORT", "8000")),
        reload=os.environ.get("NFLVERSE_API_RELOAD", "").lower() == "true",
    )


if __name__ == "__main__":
    main()
