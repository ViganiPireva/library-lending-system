"""API key authentication for write endpoints.

If `API_KEY` is set in the environment, write endpoints (POST/PATCH/DELETE)
require a matching `X-API-Key` request header. If `API_KEY` is unset, auth is
bypassed — that is the dev-mode convenience documented in the README; the
startup log warns about it, and the first bypassed request also logs once so
the dev mode is visible from request handling regardless of how the app
process was started.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from fastapi import Header, HTTPException

logger = logging.getLogger(__name__)

_dev_mode_warned = False


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> None:
    global _dev_mode_warned
    expected = os.getenv("API_KEY")
    if expected is None:
        if not _dev_mode_warned:
            logger.warning(
                "API_KEY env var not set — write endpoints are unauthenticated. "
                "Set API_KEY before production use."
            )
            _dev_mode_warned = True
        return
    if x_api_key != expected:
        raise HTTPException(
            status_code=401,
            detail={"code": "unauthorized", "message": "Invalid or missing API key"},
        )
