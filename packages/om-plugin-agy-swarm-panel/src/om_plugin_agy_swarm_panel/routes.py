"""FastAPI routes for the AGY Swarm & Subagent inspection panel plugin."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from .service import (
    _set_ui_lang,
    _tr,
    _user_can_access_conversation,
    _utc_now_iso,
    build_global_swarm_overview,
    load_session_swarm_payload,
)
from .widget import SWARM_WIDGET_BYTES, SWARM_WIDGET_ETAG

try:
    from omnigent.server.routes._auth_helpers import require_user as _omnigent_require_user
except ImportError:
    _omnigent_require_user = None


def _require_user(request: Request, auth_provider: Any) -> str | None:
    _set_ui_lang(request)
    if _omnigent_require_user is not None:
        return _omnigent_require_user(request, auth_provider)
    if auth_provider is None:
        return None
    user_id = auth_provider.get_user_id(request)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def _etag_matches(header: str | None, etag: str) -> bool:
    if header is None:
        return False
    candidates = (item.strip().removeprefix("W/") for item in header.split(","))
    return any(item in {etag, "*"} for item in candidates)


def register_routes(
    router: APIRouter,
    *,
    auth_provider: Any = None,
    conversation_store: Any = None,
) -> None:
    """Attach ``GET /usage/swarm`` and ``GET /usage/om-agy-swarm-panel.js`` to *router*."""

    @router.get("/usage/swarm")
    async def get_usage_swarm(
        request: Request,
        session_id: str | None = Query(default=None),
        scope: str = Query(default="session"),
    ) -> JSONResponse:
        """Return Native Swarm and/or Subagent division-of-labor data."""
        user_id = _require_user(request, auth_provider)
        if conversation_store is None:
            return JSONResponse(
                content={
                    "ok": True,
                    "scope": scope,
                    "fetched_at": _utc_now_iso(),
                    "has_data": False,
                    "active_count": 0,
                    "total_count": 0,
                },
                headers={"Cache-Control": "no-store"},
            )

        if scope == "global" or not session_id:
            sessions = await asyncio.to_thread(
                build_global_swarm_overview, conversation_store, user_id
            )
            total_active = sum(int(s.get("active_count", 0)) for s in sessions)
            return JSONResponse(
                content={
                    "ok": True,
                    "scope": "global",
                    "fetched_at": _utc_now_iso(),
                    "has_data": len(sessions) > 0,
                    "active_count": total_active,
                    "total_count": len(sessions),
                    "sessions": sessions,
                },
                headers={"Cache-Control": "no-store"},
            )

        conv = await asyncio.to_thread(conversation_store.get_conversation, session_id)
        if conv is None:
            return JSONResponse(
                content={
                    "ok": True,
                    "scope": "session",
                    "session_id": session_id,
                    "fetched_at": _utc_now_iso(),
                    "has_data": False,
                    "active_count": 0,
                    "total_count": 0,
                },
                headers={"Cache-Control": "no-store"},
            )

        allowed = await asyncio.to_thread(
            _user_can_access_conversation, conversation_store, conv, user_id
        )
        if not allowed:
            return JSONResponse(
                status_code=403,
                content={"ok": False, "error": _tr("无权查看该会话的子代理信息", "You are not allowed to view subagents of this session")},
                headers={"Cache-Control": "no-store"},
            )

        payload = await asyncio.to_thread(
            load_session_swarm_payload, conversation_store, conv, session_id
        )
        return JSONResponse(
            content=payload,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/usage/om-agy-swarm-panel.js", response_model=None)
    async def get_swarm_panel_widget(request: Request) -> Response:
        """Serve the self-contained Shadow DOM Swarm & Subagent drawer script."""
        headers = {
            "Cache-Control": "no-cache",
            "ETag": SWARM_WIDGET_ETAG,
            "X-Content-Type-Options": "nosniff",
        }
        if _etag_matches(request.headers.get("if-none-match"), SWARM_WIDGET_ETAG):
            return Response(status_code=304, headers=headers)
        return Response(
            content=SWARM_WIDGET_BYTES,
            media_type="application/javascript; charset=utf-8",
            headers=headers,
        )
