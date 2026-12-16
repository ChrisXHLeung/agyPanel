"""FastAPI routes for the unified AGY plugin (Swarm, Model Switcher, Quota, and Widget)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from . import quota_service as _qsvc
from . import swarm_service as _ssvc
from .quota_service import (
    _MODEL_ID_RE,
    AgyModelsService,
    AgyQuotaService,
    AgySessionBusyError,
    _is_antigravity_conversation,
    _match_model_entry,
    _set_ui_lang,
    _tr,
    _user_can_access_conversation,
    _utc_now_iso,
)
from .swarm_service import (
    build_global_swarm_overview,
    load_session_swarm_payload,
    load_swarm_member_transcript,
)
from .widget import PANEL_WIDGET_BYTES, PANEL_WIDGET_ETAG


def _etag_matches(header: str | None, etag: str) -> bool:
    if header is None:
        return False
    candidates = (item.strip().removeprefix("W/") for item in header.split(","))
    return any(item in {etag, "*"} for item in candidates)


def _require_user(request: Request, auth_provider: Any) -> str | None:
    """Enforce authentication via *auth_provider*, failing closed with 401."""
    _set_ui_lang(request)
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
    quota_service: AgyQuotaService | None = None,
    models_service: AgyModelsService | None = None,
    model_injector: Callable[[Path, str], None] | None = None,
) -> None:
    """Attach AGY quota, model switcher, swarm inspection, and unified widget routes."""
    q_service = quota_service or AgyQuotaService()
    catalog_service = models_service or AgyModelsService()
    switch_locks: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}

    def _session_switch_lock(session_id: str) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        entry = switch_locks.get(session_id)
        if entry is None or entry[0] is not loop:
            lock = asyncio.Lock()
            switch_locks[session_id] = (loop, lock)
            return lock
        return entry[1]

    @router.get("/usage/quota")
    async def get_usage_quota(
        request: Request,
        refresh: bool = Query(default=False),
    ) -> JSONResponse:
        """Return cached or freshly fetched AGY 5-hour and weekly quota pools."""
        _require_user(request, auth_provider)
        payload = await q_service.get_quota(refresh=refresh)
        return JSONResponse(
            content=payload,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/usage/agy-models")
    async def get_agy_models(
        request: Request,
        refresh: bool = Query(default=False),
    ) -> JSONResponse:
        """Return cached or freshly fetched AGY CLI models."""
        _require_user(request, auth_provider)
        payload = await catalog_service.get_models(refresh=refresh)
        return JSONResponse(
            content=payload,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/usage/agy-session/{session_id}")
    async def get_agy_session(
        request: Request,
        session_id: str,
    ) -> JSONResponse:
        """Inspect whether *session_id* is an Antigravity session and its active model."""
        user_id = _require_user(request, auth_provider)
        if conversation_store is None:
            return JSONResponse(
                content={"is_antigravity": False, "session_id": session_id},
                headers={"Cache-Control": "no-store"},
            )
        conv = await asyncio.to_thread(conversation_store.get_conversation, session_id)
        if conv is None:
            return JSONResponse(
                status_code=404,
                content={"error": "Session not found"},
                headers={"Cache-Control": "no-store"},
            )
        allowed = await asyncio.to_thread(
            _user_can_access_conversation, conversation_store, conv, user_id
        )
        if not allowed:
            return JSONResponse(
                status_code=403,
                content={"error": "Forbidden"},
                headers={"Cache-Control": "no-store"},
            )
        if not _is_antigravity_conversation(conv):
            return JSONResponse(
                content={"is_antigravity": False, "session_id": session_id},
                headers={"Cache-Control": "no-store"},
            )

        tmux_state = await asyncio.to_thread(_qsvc._inspect_agy_session_tmux, conv)
        cached_models = catalog_service.peek_cached_models()
        if not cached_models:
            catalog_res = await catalog_service.get_models()
            cached_models = list(catalog_res.get("models") or [])

        if tmux_state["live"]:
            candidates = (
                conv.reported_model,
                conv.model_override,
                tmux_state["pane_model_hint"],
            )
        else:
            candidates = (
                conv.model_override,
                conv.reported_model,
            )
        matched = _match_model_entry(cached_models, *candidates)
        current_model = (
            matched["display_name"]
            if matched is not None
            else next((c for c in candidates if c), None)
        )
        current_model_id = matched["id"] if matched is not None else None

        return JSONResponse(
            content={
                "is_antigravity": True,
                "session_id": session_id,
                "bridge_id": tmux_state["bridge_id"],
                "live": tmux_state["live"],
                "busy": tmux_state["busy"],
                "current_model": current_model,
                "current_model_id": current_model_id,
                "model_override": conv.model_override,
                "reported_model": conv.reported_model,
            },
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/usage/agy-session/{session_id}/model")
    async def switch_agy_session_model(
        request: Request,
        session_id: str,
    ) -> JSONResponse:
        """Switch an Antigravity session's model live via tmux or save for next launch."""
        user_id = _require_user(request, auth_provider)
        if conversation_store is None:
            return JSONResponse(
                status_code=503,
                content={"ok": False, "error": "Conversation store is unavailable"},
            )
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("model"), str):
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": _tr("请求体必须包含有效的 model 字符串", "Request body must include a valid model string")},
            )
        model_id = body["model"].strip()
        if not _MODEL_ID_RE.fullmatch(model_id):
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": _tr(f"非法的模型 ID 格式: {model_id!r}", f"Invalid model ID format: {model_id!r}")},
            )

        conv = await asyncio.to_thread(conversation_store.get_conversation, session_id)
        if conv is None:
            return JSONResponse(
                status_code=404,
                content={"ok": False, "error": _tr("会话不存在", "Session not found")},
            )
        allowed = await asyncio.to_thread(
            _user_can_access_conversation, conversation_store, conv, user_id
        )
        if not allowed:
            return JSONResponse(
                status_code=403,
                content={"ok": False, "error": _tr("无权操作该会话", "You are not allowed to modify this session")},
            )
        if not _is_antigravity_conversation(conv):
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": _tr("当前会话不是 Antigravity 会话", "This session is not an Antigravity session")},
            )

        catalog = await catalog_service.get_models()
        models = list(catalog.get("models") or [])
        matched = _match_model_entry(models, model_id)
        if matched is None:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": _tr(f"未知的模型 ID: {model_id}", f"Unknown model ID: {model_id}")},
            )
        canonical_id = matched["id"]
        display_name = matched["display_name"]

        async with _session_switch_lock(session_id):
            tmux_state = await asyncio.to_thread(_qsvc._inspect_agy_session_tmux, conv)
            if tmux_state["live"]:
                if tmux_state["busy"]:
                    return JSONResponse(
                        status_code=409,
                        content={
                            "ok": False,
                            "error": _tr("当前会话正在生成回复，请等待本轮完成后再切换模型", "The session is generating a reply; wait for this turn to finish before switching models"),
                        },
                    )
                try:
                    if model_injector is not None:
                        await asyncio.to_thread(
                            model_injector, tmux_state["bridge_dir"], canonical_id
                        )
                    else:
                        await asyncio.to_thread(
                            _qsvc.inject_agy_model_command,
                            tmux_state["bridge_dir"],
                            model_id=canonical_id,
                        )
                except AgySessionBusyError as exc:
                    return JSONResponse(
                        status_code=409,
                        content={"ok": False, "error": str(exc)},
                    )
                except (RuntimeError, ValueError) as exc:
                    return JSONResponse(
                        status_code=503,
                        content={"ok": False, "error": str(exc)[:240]},
                    )

                await asyncio.to_thread(
                    conversation_store.update_conversation,
                    session_id,
                    model_override=canonical_id,
                    reported_model=display_name,
                )
                return JSONResponse(
                    content={
                        "ok": True,
                        "mode": "live",
                        "model_id": canonical_id,
                        "display_name": display_name,
                        "detail": _tr(f"已切换到 {display_name}", f"Switched to {display_name}"),
                    },
                    headers={"Cache-Control": "no-store"},
                )

            await asyncio.to_thread(
                conversation_store.update_conversation,
                session_id,
                model_override=canonical_id,
            )
            return JSONResponse(
                content={
                    "ok": True,
                    "mode": "saved_for_next_launch",
                    "model_id": canonical_id,
                    "display_name": display_name,
                    "detail": _tr(f"会话当前休眠，已保存 {display_name}，下次唤醒生效", f"Session is asleep; saved {display_name}, takes effect on next wake"),
                },
                headers={"Cache-Control": "no-store"},
            )

    @router.get("/usage/swarm")
    async def get_usage_swarm(
        request: Request,
        session_id: str | None = Query(default=None),
        scope: str = Query(default="session"),
    ) -> JSONResponse:
        """Return Native Swarm and/or Subagent division-of-labor, org_chart, and workflow data."""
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
            _ssvc._user_can_access_conversation, conversation_store, conv, user_id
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

    @router.get("/usage/swarm/transcript", response_model=None)
    async def get_swarm_member_transcript(
        request: Request,
        session_id: str = Query(...),
        member: str = Query(...),
        limit: int = Query(default=40, ge=1, le=100),
    ) -> JSONResponse:
        """Return recent read-only transcript steps for a native /swarm member."""
        _set_ui_lang(request)
        user_id = _require_user(request, auth_provider)

        if conversation_store is None:
            return JSONResponse(
                status_code=404,
                content={"ok": False, "error": _tr("会话存储不可用", "Conversation store unavailable")},
                headers={"Cache-Control": "no-store"},
            )

        conv = await asyncio.to_thread(conversation_store.get_conversation, session_id)
        if conv is None:
            return JSONResponse(
                status_code=404,
                content={"ok": False, "error": _tr("未找到对应会话", "Session not found")},
                headers={"Cache-Control": "no-store"},
            )

        allowed = await asyncio.to_thread(
            _user_can_access_conversation, conversation_store, conv, user_id
        )
        if not allowed:
            return JSONResponse(
                status_code=403,
                content={"ok": False, "error": _tr("无权查看该成员日志", "You are not allowed to view logs of this member")},
                headers={"Cache-Control": "no-store"},
            )

        payload = await asyncio.to_thread(
            load_swarm_member_transcript,
            conversation_store,
            conv,
            session_id,
            member,
            limit=limit,
        )
        if payload is None:
            return JSONResponse(
                status_code=404,
                content={"ok": False, "error": _tr("未找到该成员的工作日志", "Transcript not found for this member")},
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(
            content=payload,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/usage/agypanel.js", response_model=None)
    async def get_agypanel_js(request: Request) -> Response:
        """Serve the agyPanel Shadow DOM widget script."""
        headers = {
            "Cache-Control": "no-cache",
            "ETag": PANEL_WIDGET_ETAG,
            "X-Content-Type-Options": "nosniff",
        }
        if _etag_matches(request.headers.get("if-none-match"), PANEL_WIDGET_ETAG):
            return Response(status_code=304, headers=headers)
        return Response(
            content=PANEL_WIDGET_BYTES,
            media_type="application/javascript; charset=utf-8",
            headers=headers,
        )
