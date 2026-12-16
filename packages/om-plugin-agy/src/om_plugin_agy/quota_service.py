"""AGY 5-hour & weekly quota, model catalog, and live tmux model switching services."""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import os
import re
import shutil
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# --- UI language (follows the browser/OS language via Accept-Language) ---
_UI_LANG_ZH: contextvars.ContextVar[bool] = contextvars.ContextVar("om_agy_ui_lang_zh", default=False)


def _accept_language_is_zh(header: str | None) -> bool:
    """Return True when the primary Accept-Language tag is Chinese (``zh*``)."""
    if not header:
        return False
    first = header.split(",", 1)[0].split(";", 1)[0].strip().lower()
    return first.startswith("zh")


def _set_ui_lang(request: Any) -> None:
    """Bind the request's preferred UI language for ``_tr`` in this context."""
    try:
        header = request.headers.get("accept-language")
    except Exception:
        header = None
    _UI_LANG_ZH.set(_accept_language_is_zh(header))


def _tr(zh: str, en: str) -> str:
    """Pick the Chinese or English message for the current request (English by default)."""
    return zh if _UI_LANG_ZH.get() else en


_DEFAULT_CACHE_TTL_SECONDS = 120.0
_DEFAULT_MODELS_CACHE_TTL_SECONDS = 600.0
_DEFAULT_TIMEOUT_SECONDS = 20

_POOL_LINE_RE = re.compile(
    r"^(?P<pool>.+?)\t+(?P<window>[^\t]+?)\t+(?P<pct>\d{1,3})%(?:\t+(?P<reset>.*))?$"
)
_TTY_LINE_RE = re.compile(
    r"^(?P<pool>.+?)\s{2,}(?P<window>(?:Weekly|Five Hour)[^\n]*?)\s{2,}(?P<pct>\d{1,3})%(?:\s{2,}(?P<reset>.*))?$",
    re.IGNORECASE,
)
_TTY_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})\s+UTC$", re.IGNORECASE)

_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,128}$")
_MODEL_PASTE_BUFFER = "omnigent-agy-model-paste"
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_MODEL_LINE_RE = re.compile(
    r"^(?P<id>[A-Za-z0-9][A-Za-z0-9._:/-]*)(?:\t+|\s{2,})(?P<name>.+?)\s*$"
)
_MODEL_SET_RE = re.compile(r"Model set to\s+(.+)$")

_FALLBACK_BRIDGE_ID_LABEL_KEY = "omnigent.antigravity_native.bridge_id"
_FALLBACK_AGY_ACTIVE_MARKER = "esc to cancel"


class AgySessionBusyError(RuntimeError):
    """Raised when the target agy TUI is mid-turn or blocked on an interactive modal."""


def resolve_agy_bin() -> str:
    """Locate the ``agy`` executable via env, PATH, or ``~/.local/bin/agy``."""
    env_bin = os.environ.get("OMNIGENT_AGY_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    which_bin = shutil.which("agy")
    if which_bin:
        return which_bin
    return str(Path.home() / ".local" / "bin" / "agy")


_resolve_agy_bin = resolve_agy_bin


def _normalize_reset_at(raw_reset: str | None) -> str | None:
    """Normalize AGY reset timestamp strings to ISO-8601 UTC or ``None``."""
    if not raw_reset:
        return None
    val = raw_reset.strip()
    if not val:
        return None
    m = _TTY_TS_RE.fullmatch(val)
    if m:
        return f"{m.group(1)}T{m.group(2)}:00Z"
    return val


def _pool_identity(name: str) -> tuple[str, str]:
    """Derive stable pool ID and compact display name."""
    lower = name.lower()
    if "gemini" in lower:
        return "gemini", "Gemini"
    if "claude" in lower or "gpt" in lower:
        return "claude_gpt", "Claude/GPT"
    slug = re.sub(r"[^a-z0-9]+", "_", lower).strip("_") or "pool"
    return slug, name


def _window_key(label: str) -> str | None:
    """Map an AGY quota window label to ``five_hour`` or ``weekly``."""
    lower = label.lower()
    if "five hour" in lower or "5h" in lower or "5-hour" in lower:
        return "five_hour"
    if "weekly" in lower or "week" in lower:
        return "weekly"
    return None


def parse_agy_quota_output(raw: str) -> list[dict[str, Any]]:
    """Parse ``agy -p /quota`` stdout (TSV or TTY-aligned) into structured pools."""
    pools_by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.lower() == "quota:":
            continue
        m = _POOL_LINE_RE.match(raw_line.strip("\r\n")) or _TTY_LINE_RE.match(line)
        if not m:
            continue

        pool_name = m.group("pool").strip()
        window_label = m.group("window").strip()
        wkey = _window_key(window_label)
        if wkey is None:
            continue

        try:
            pct = max(0, min(100, int(m.group("pct"))))
        except (TypeError, ValueError):
            continue

        reset_at = _normalize_reset_at(m.group("reset"))
        pool_id, short_name = _pool_identity(pool_name)
        if pool_id not in pools_by_id:
            pools_by_id[pool_id] = {
                "id": pool_id,
                "name": pool_name,
                "short_name": short_name,
                "five_hour": None,
                "weekly": None,
            }
            order.append(pool_id)

        pools_by_id[pool_id][wkey] = {
            "remaining_pct": pct,
            "reset_at": reset_at,
        }

    return [pools_by_id[pid] for pid in order]


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = float(raw)
        return val if val > 0 else default
    except ValueError:
        return default


def _read_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val > 0 else default
    except ValueError:
        return default


class AgyQuotaService:
    """Async singleflight + TTL-cached wrapper around ``agy -p /quota``."""

    def __init__(
        self,
        *,
        cache_ttl_seconds: float | None = None,
        timeout_seconds: int | None = None,
        agy_bin: str | None = None,
    ) -> None:
        self.cache_ttl_seconds = (
            cache_ttl_seconds
            if cache_ttl_seconds is not None
            else _read_float_env("OMNIGENT_QUOTA_CACHE_TTL_SECONDS", _DEFAULT_CACHE_TTL_SECONDS)
        )
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else _read_int_env("OMNIGENT_QUOTA_TIMEOUT_SECONDS", _DEFAULT_TIMEOUT_SECONDS)
        )
        self._agy_bin = agy_bin
        self._cached_snapshot: dict[str, Any] | None = None
        self._cached_at_mono: float = 0.0
        self._inflight: asyncio.Task[dict[str, Any]] | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    def _agy_executable(self) -> str:
        return self._agy_bin or resolve_agy_bin()

    async def _run_agy_quota(self) -> list[dict[str, Any]]:
        agy_bin = self._agy_executable()
        proc = await asyncio.create_subprocess_exec(
            agy_bin,
            "-p",
            "/quota",
            "--print-timeout",
            f"{self.timeout_seconds}s",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=self.timeout_seconds + 5,
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"agy /quota timed out after {self.timeout_seconds + 5}s") from exc

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            msg = stderr or stdout or f"exit {proc.returncode}"
            raise RuntimeError(msg[:240])

        pools = parse_agy_quota_output(stdout)
        if not pools:
            raise RuntimeError("agy /quota returned no recognizable quota lines")
        return pools

    async def _fetch_and_update(self) -> dict[str, Any]:
        try:
            pools = await self._run_agy_quota()
        except Exception as exc:
            err_msg = str(exc).strip() or type(exc).__name__
            if len(err_msg) > 240:
                err_msg = err_msg[:237] + "..."
            if self._cached_snapshot is not None:
                return {
                    **self._cached_snapshot,
                    "ok": True,
                    "cached": True,
                    "stale": True,
                    "error": err_msg,
                }
            return {
                "ok": False,
                "source": "agy",
                "fetched_at": _utc_now_iso(),
                "cache_ttl_seconds": self.cache_ttl_seconds,
                "cached": False,
                "stale": False,
                "error": err_msg,
                "pools": [],
            }

        snapshot = {
            "ok": True,
            "source": "agy",
            "fetched_at": _utc_now_iso(),
            "cache_ttl_seconds": self.cache_ttl_seconds,
            "cached": False,
            "stale": False,
            "error": None,
            "pools": pools,
        }
        self._cached_snapshot = snapshot
        self._cached_at_mono = time.monotonic()
        return dict(snapshot)

    def _ensure_inflight_locked(self) -> asyncio.Task[dict[str, Any]]:
        if self._inflight is None or self._inflight.done():
            task = asyncio.create_task(self._fetch_and_update())

            def _cleanup(done_task: asyncio.Task[dict[str, Any]]) -> None:
                if self._inflight is done_task:
                    self._inflight = None
                if not done_task.cancelled():
                    done_task.exception()

            task.add_done_callback(_cleanup)
            self._inflight = task
        return self._inflight

    async def get_quota(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return cached or freshly fetched AGY quota data."""
        task: asyncio.Task[dict[str, Any]] | None = None
        async with self._get_lock():
            now_mono = time.monotonic()
            has_cache = self._cached_snapshot is not None
            is_fresh = has_cache and (now_mono - self._cached_at_mono) < self.cache_ttl_seconds

            if not refresh and is_fresh and self._cached_snapshot is not None:
                return {
                    **self._cached_snapshot,
                    "cached": True,
                    "stale": False,
                }

            if not refresh and has_cache and self._cached_snapshot is not None:
                self._ensure_inflight_locked()
                return {
                    **self._cached_snapshot,
                    "cached": True,
                    "stale": True,
                }

            task = self._ensure_inflight_locked()

        result = await asyncio.shield(task)
        return dict(result)


def _model_group(model_id: str, display_name: str) -> str:
    """Assign a UI optgroup name for an AGY model."""
    combined = f"{model_id} {display_name}".lower()
    if "orchestrator" in combined:
        return "Orchestrator"
    if "gemini" in combined:
        return "Gemini"
    if "claude" in combined:
        return "Claude"
    if "gpt" in combined:
        return "GPT"
    return "Other"


def parse_agy_models_output(raw: str) -> list[dict[str, str]]:
    """Parse ``agy models`` stdout into a deduplicated, grouped model list."""
    models: list[dict[str, str]] = []
    seen: set[str] = set()

    for raw_line in raw.splitlines():
        segment = raw_line.split("\r")[-1]
        cleaned = _ANSI_ESCAPE_RE.sub("", segment).strip()
        if not cleaned or "fetching available models" in cleaned.lower():
            continue
        m = _MODEL_LINE_RE.match(cleaned)
        if not m:
            continue
        model_id = m.group("id").strip()
        display_name = m.group("name").strip()
        if not _MODEL_ID_RE.fullmatch(model_id) or not display_name:
            continue
        if model_id in seen:
            continue
        seen.add(model_id)
        models.append(
            {
                "id": model_id,
                "display_name": display_name,
                "group": _model_group(model_id, display_name),
            }
        )

    return models


class AgyModelsService:
    """Async singleflight + TTL-cached wrapper around ``agy models``."""

    def __init__(
        self,
        *,
        cache_ttl_seconds: float | None = None,
        timeout_seconds: int | None = None,
        agy_bin: str | None = None,
    ) -> None:
        self.cache_ttl_seconds = (
            cache_ttl_seconds
            if cache_ttl_seconds is not None
            else _read_float_env(
                "OMNIGENT_MODELS_CACHE_TTL_SECONDS", _DEFAULT_MODELS_CACHE_TTL_SECONDS
            )
        )
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else _read_int_env("OMNIGENT_QUOTA_TIMEOUT_SECONDS", _DEFAULT_TIMEOUT_SECONDS)
        )
        self._agy_bin = agy_bin
        self._cached_snapshot: dict[str, Any] | None = None
        self._cached_at_mono: float = 0.0
        self._inflight: asyncio.Task[dict[str, Any]] | None = None
        self._lock_loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock = asyncio.Lock()
            self._lock_loop = loop
        return self._lock

    def _agy_executable(self) -> str:
        return self._agy_bin or resolve_agy_bin()

    def peek_cached_models(self) -> list[dict[str, str]]:
        """Return cached models synchronously without spawning a subprocess."""
        if self._cached_snapshot is None:
            return []
        models = self._cached_snapshot.get("models")
        return list(models) if isinstance(models, list) else []

    async def _run_agy_models(self) -> list[dict[str, str]]:
        agy_bin = self._agy_executable()
        proc = await asyncio.create_subprocess_exec(
            agy_bin,
            "models",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=self.timeout_seconds + 5,
            )
        except TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"agy models timed out after {self.timeout_seconds + 5}s") from exc

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            msg = stderr or stdout or f"exit {proc.returncode}"
            raise RuntimeError(msg[:240])

        models = parse_agy_models_output(stdout)
        if not models:
            raise RuntimeError("agy models returned no recognizable models")
        return models

    async def _fetch_and_update(self) -> dict[str, Any]:
        try:
            models = await self._run_agy_models()
        except Exception as exc:
            err_msg = str(exc).strip() or type(exc).__name__
            if len(err_msg) > 240:
                err_msg = err_msg[:237] + "..."
            if self._cached_snapshot is not None:
                return {
                    **self._cached_snapshot,
                    "ok": True,
                    "cached": True,
                    "stale": True,
                    "error": err_msg,
                }
            return {
                "ok": False,
                "source": "agy",
                "fetched_at": _utc_now_iso(),
                "cache_ttl_seconds": self.cache_ttl_seconds,
                "cached": False,
                "stale": False,
                "error": err_msg,
                "models": [],
            }

        snapshot = {
            "ok": True,
            "source": "agy",
            "fetched_at": _utc_now_iso(),
            "cache_ttl_seconds": self.cache_ttl_seconds,
            "cached": False,
            "stale": False,
            "error": None,
            "models": models,
        }
        self._cached_snapshot = snapshot
        self._cached_at_mono = time.monotonic()
        return dict(snapshot)

    def _ensure_inflight_locked(self) -> asyncio.Task[dict[str, Any]]:
        if self._inflight is None or self._inflight.done():
            task = asyncio.create_task(self._fetch_and_update())

            def _cleanup(done_task: asyncio.Task[dict[str, Any]]) -> None:
                if self._inflight is done_task:
                    self._inflight = None
                if not done_task.cancelled():
                    done_task.exception()

            task.add_done_callback(_cleanup)
            self._inflight = task
        return self._inflight

    async def get_models(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return cached or freshly fetched AGY model catalog."""
        task: asyncio.Task[dict[str, Any]] | None = None
        async with self._get_lock():
            now_mono = time.monotonic()
            has_cache = self._cached_snapshot is not None
            is_fresh = has_cache and (now_mono - self._cached_at_mono) < self.cache_ttl_seconds

            if not refresh and is_fresh and self._cached_snapshot is not None:
                return {
                    **self._cached_snapshot,
                    "cached": True,
                    "stale": False,
                }

            if not refresh and has_cache and self._cached_snapshot is not None:
                self._ensure_inflight_locked()
                return {
                    **self._cached_snapshot,
                    "cached": True,
                    "stale": True,
                }

            task = self._ensure_inflight_locked()

        result = await asyncio.shield(task)
        return dict(result)


def _bridge_id_label_key() -> str:
    try:
        from omnigent.harnesses.antigravity_native.bridge import (
            ANTIGRAVITY_NATIVE_BRIDGE_ID_LABEL_KEY,
        )

        return str(ANTIGRAVITY_NATIVE_BRIDGE_ID_LABEL_KEY)
    except ImportError:
        return _FALLBACK_BRIDGE_ID_LABEL_KEY


def _is_antigravity_conversation(conv: Any) -> bool:
    """Return whether *conv* is an Antigravity native session."""
    labels = getattr(conv, "labels", None) or {}
    if labels.get("omnigent.wrapper") in (
        "antigravity-native-ui",
        "antigravity-native-ui-subagent",
    ):
        return True
    harness_override = getattr(conv, "harness_override", None) or ""
    if harness_override.lower() in ("antigravity-native", "antigravity"):
        return True
    return _bridge_id_label_key() in labels


def _user_can_access_conversation(
    conversation_store: Any,
    conv: Any,
    user_id: str | None,
) -> bool:
    """Check whether *user_id* owns or has access to *conv*."""
    if user_id is None:
        return True
    root_id = getattr(conv, "root_conversation_id", None) or conv.id
    try:
        owner = conversation_store.get_session_owner(root_id)
        if owner == user_id:
            return True
    except Exception:
        pass
    after: str | None = None
    target_ids = {conv.id, root_id}
    while True:
        try:
            page = conversation_store.list_conversations(
                limit=200,
                after=after,
                accessible_by=user_id,
            )
        except Exception:
            return False
        for item in page.data:
            if item.id in target_ids:
                return True
        if not page.has_more:
            break
        after = page.last_id
    return False


def _match_model_entry(
    models: list[dict[str, str]],
    *candidates: str | None,
) -> dict[str, str] | None:
    """Match a model id or display name against the parsed AGY model catalog."""
    by_id = {m["id"].lower(): m for m in models}
    by_name = {m["display_name"].lower(): m for m in models}
    for cand in candidates:
        if not cand or not isinstance(cand, str):
            continue
        key = cand.strip().lower()
        if not key:
            continue
        if key in by_id:
            return by_id[key]
        if key in by_name:
            return by_name[key]
    return None


def _is_pane_busy(pane: str) -> bool:
    """Return True if the agy pane is generating or blocked on an interactive modal."""
    try:
        from omnigent.harnesses.antigravity_native.bridge import _AGY_ACTIVE_MARKER

        active_marker = _AGY_ACTIVE_MARKER
    except ImportError:
        active_marker = _FALLBACK_AGY_ACTIVE_MARKER

    if active_marker in pane:
        return True
    if "Do you trust the contents" in pane:
        return True
    return "↑/↓ Navigate · enter Select" in pane


def _extract_pane_model_hint(pane: str) -> str | None:
    """Best-effort extraction of the active model name from an agy TUI pane."""
    lines = [line.strip() for line in pane.splitlines() if line.strip()]
    for line in reversed(lines):
        m = _MODEL_SET_RE.search(line)
        if m:
            return m.group(1).strip()
    for line in reversed(lines[-6:]):
        if "? for shortcuts" in line:
            tail = line.split("? for shortcuts", 1)[1].strip()
            if tail:
                parts = [p.strip() for p in tail.split("·") if p.strip()]
                if parts:
                    effort = parts[-1].lower()
                    if (
                        effort in ("none", "low", "medium", "high", "xhigh", "max")
                        and len(parts) >= 2
                    ):
                        model_base = parts[-2]
                        if len(parts) >= 3 and parts[0].lower() == "orchestrator":
                            return (
                                f"Orchestrator ({parts[-1].capitalize()})"
                                if "orchestrator" in model_base.lower()
                                else f"{model_base} ({parts[-1].capitalize()})"
                            )
                        return f"{model_base} ({parts[-1].capitalize()})"
                    return tail
    return None


def _inspect_agy_session_tmux(conv: Any) -> dict[str, Any]:
    """Inspect live tmux status and pane hint for an Antigravity conversation."""
    from omnigent.harnesses.antigravity_native.bridge import (
        ANTIGRAVITY_NATIVE_BRIDGE_ID_LABEL_KEY,
        _capture_pane,
        _session_alive,
        bridge_dir_for_bridge_id,
        read_tmux_info,
    )

    labels = getattr(conv, "labels", None) or {}
    bridge_id = labels.get(ANTIGRAVITY_NATIVE_BRIDGE_ID_LABEL_KEY) or conv.id
    bridge_dir = bridge_dir_for_bridge_id(bridge_id)
    tmux_info = read_tmux_info(bridge_dir)
    if tmux_info is None:
        return {
            "bridge_id": bridge_id,
            "bridge_dir": bridge_dir,
            "live": False,
            "busy": False,
            "pane_model_hint": None,
        }
    socket_path = tmux_info["socket_path"]
    tmux_target = tmux_info["tmux_target"]
    if not _session_alive(socket_path, tmux_target):
        return {
            "bridge_id": bridge_id,
            "bridge_dir": bridge_dir,
            "live": False,
            "busy": False,
            "pane_model_hint": None,
        }
    pane = _capture_pane(socket_path, tmux_target)
    return {
        "bridge_id": bridge_id,
        "bridge_dir": bridge_dir,
        "live": True,
        "busy": _is_pane_busy(pane),
        "pane_model_hint": _extract_pane_model_hint(pane),
    }


def inject_agy_model_command(
    bridge_dir: Path,
    *,
    model_id: str,
    timeout_s: float = 5.0,
) -> None:
    """Switch the running agy TUI to *model_id* via ``/model <model_id>``."""
    from omnigent.harnesses.antigravity_native.bridge import (
        _agy_input_region,
        _capture_pane,
        _draft_in_input_region,
        _format_pane_debug_tail,
        _paste_payload_bytes,
        _run_tmux,
        _session_alive,
        read_tmux_info,
    )

    if not _MODEL_ID_RE.fullmatch(model_id):
        raise ValueError(f"Invalid model id: {model_id!r}")

    info = read_tmux_info(bridge_dir)
    if info is None:
        raise RuntimeError(_tr("当前会话未启动终端（tmux 信息不存在）", "This session has no terminal running (tmux info missing)"))
    socket_path = info["socket_path"]
    tmux_target = info["tmux_target"]
    if not _session_alive(socket_path, tmux_target):
        raise RuntimeError(_tr("Antigravity 终端已退出，请先唤醒或重启会话", "The Antigravity terminal has exited; wake or restart the session first"))

    pane_before = _capture_pane(socket_path, tmux_target)
    if _is_pane_busy(pane_before):
        raise AgySessionBusyError(_tr("当前会话正在生成回复或有交互弹窗，请等待完成后再切换模型", "The session is generating a reply or showing an interactive prompt; wait for it to finish before switching models"))

    _run_tmux(socket_path, "send-keys", "-t", tmux_target, "C-a")
    _run_tmux(socket_path, "send-keys", "-t", tmux_target, "C-k")
    baseline_region = _agy_input_region(_capture_pane(socket_path, tmux_target))

    command_text = f"/model {model_id}"
    paste_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=bridge_dir, prefix="model_paste_", suffix=".bin", delete=False
        ) as paste_file:
            paste_path = paste_file.name
            paste_file.write(_paste_payload_bytes(command_text))
        _run_tmux(socket_path, "load-buffer", "-b", _MODEL_PASTE_BUFFER, paste_path)
        _run_tmux(
            socket_path,
            "paste-buffer",
            "-p",
            "-d",
            "-b",
            _MODEL_PASTE_BUFFER,
            "-t",
            tmux_target,
        )
    finally:
        if paste_path is not None:
            with contextlib.suppress(OSError):
                os.unlink(paste_path)

    paste_deadline = time.monotonic() + min(2.5, timeout_s)
    draft_seen = False
    last_pane = ""
    while time.monotonic() < paste_deadline:
        pane = _capture_pane(socket_path, tmux_target)
        last_pane = pane or last_pane
        if _draft_in_input_region(pane, command_text, baseline_region, extra_needles=(model_id,)):
            draft_seen = True
            break
        time.sleep(0.05)

    if not draft_seen:
        raise RuntimeError(
            _tr("模型切换命令未能渲染到终端输入框; ", "The model switch command did not appear in the terminal input; ") +
            f"pane_tail:\n{_format_pane_debug_tail(last_pane)}"
        )

    time.sleep(0.15)
    prior_model_set_count = pane_before.count("Model set to")

    for attempt in range(2):
        if attempt > 0:
            _run_tmux(socket_path, "send-keys", "-t", tmux_target, "Escape")
            time.sleep(0.1)
        _run_tmux(socket_path, "send-keys", "-t", tmux_target, "Enter")

        verify_deadline = time.monotonic() + 2.0
        while time.monotonic() < verify_deadline:
            if not _session_alive(socket_path, tmux_target):
                raise RuntimeError(_tr("Antigravity 终端在切换模型时退出", "The Antigravity terminal exited while switching models"))
            pane = _capture_pane(socket_path, tmux_target)
            last_pane = pane or last_pane
            if pane.count("Model set to") > prior_model_set_count:
                return
            if pane and not _draft_in_input_region(
                pane, command_text, baseline_region, extra_needles=(model_id,)
            ):
                return
            time.sleep(0.08)

    raise RuntimeError(
        _tr("终端未能确认执行 /model 命令; ", "The terminal did not confirm the /model command; ") +
        f"pane_tail:\n{_format_pane_debug_tail(last_pane)}"
    )
