"""FastAPI routes for AGY quota and its floating dock widget script."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from .service import AgyQuotaService
from .widget import WIDGET_BYTES, WIDGET_ETAG


def _etag_matches(header: str | None, etag: str) -> bool:
    if header is None:
        return False
    candidates = (item.strip().removeprefix("W/") for item in header.split(","))
    return any(item in {etag, "*"} for item in candidates)


def _require_user(request: Request, auth_provider: Any) -> str | None:
    if auth_provider is None:
        return None
    user_id = auth_provider.get_user_id(request)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def register_routes(
    router: APIRouter,
    *,
    auth_provider: Any = None,
    conversation_store: Any = None,
    service: AgyQuotaService | None = None,
) -> None:
    """Attach ``GET /usage/quota`` and ``GET /usage/om-agy-quota.js`` to *router*."""
    _ = conversation_store  # Accepted for shared plugin composability contract.
    quota_service = service or AgyQuotaService()

    @router.get("/usage/quota")
    async def get_usage_quota(
        request: Request,
        refresh: bool = Query(default=False),
    ) -> JSONResponse:
        """Return cached or freshly fetched AGY 5-hour and weekly quota pools."""
        _require_user(request, auth_provider)
        payload = await quota_service.get_quota(refresh=refresh)
        return JSONResponse(
            content=payload,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/usage/om-agy-quota.js", response_model=None)
    async def get_om_agy_quota_js(request: Request) -> Response:
        """Serve the standalone Shadow DOM AGY quota widget script."""
        headers = {
            "Cache-Control": "no-cache",
            "ETag": WIDGET_ETAG,
            "X-Content-Type-Options": "nosniff",
        }
        if _etag_matches(request.headers.get("if-none-match"), WIDGET_ETAG):
            return Response(status_code=304, headers=headers)
        return Response(
            content=WIDGET_BYTES,
            media_type="application/javascript; charset=utf-8",
            headers=headers,
        )
