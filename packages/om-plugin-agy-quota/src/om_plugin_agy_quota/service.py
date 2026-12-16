"""AGY CLI 5-hour & weekly quota service and singleflight cache."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_DEFAULT_CACHE_TTL_SECONDS = 120.0
_DEFAULT_TIMEOUT_SECONDS = 20

_POOL_LINE_RE = re.compile(
    r"^(?P<pool>.+?)\t+(?P<window>[^\t]+?)\t+(?P<pct>\d{1,3})%(?:\t+(?P<reset>.*))?$"
)
_TTY_LINE_RE = re.compile(
    r"^(?P<pool>.+?)\s{2,}(?P<window>(?:Weekly|Five Hour)[^\n]*?)\s{2,}(?P<pct>\d{1,3})%(?:\s{2,}(?P<reset>.*))?$",
    re.IGNORECASE,
)
_TTY_TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})\s+UTC$", re.IGNORECASE)


def resolve_agy_bin() -> str:
    """Locate the ``agy`` executable via env, PATH, or ``~/.local/bin/agy``."""
    env_bin = os.environ.get("OMNIGENT_AGY_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    which_bin = shutil.which("agy")
    if which_bin:
        return which_bin
    return str(Path.home() / ".local" / "bin" / "agy")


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
