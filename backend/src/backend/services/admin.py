from __future__ import annotations

import hmac

from fastapi import HTTPException, Request, status

from backend.config import get_settings


def require_admin(request: Request) -> None:
    configured_key = get_settings().ADMIN_API_KEY
    if not configured_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Administrative API is disabled until ADMIN_API_KEY is configured.",
        )
    supplied_key = request.headers.get("X-Admin-API-Key", "")
    if not supplied_key or not hmac.compare_digest(supplied_key, configured_key):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required.")
