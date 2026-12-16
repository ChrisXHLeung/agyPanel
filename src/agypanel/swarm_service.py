"""Read-only Swarm & Subagent division-of-labor data services."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .quota_service import _UI_LANG_ZH, _accept_language_is_zh, _set_ui_lang, _tr

_MAX_TREE_DEPTH = 4
_MAX_TREE_CHILDREN = 100
_TRANSCRIPT_TAIL_BYTES = 65536
_STEPS_TAIL_BYTES = 524288
_FULL_STEPS_TAIL_BYTES = 1048576
_BOARD_TAIL_LIMIT = 60
_SINGLE_TIMELINE_ITEM_LIMIT = 150
_PLAN_SKIP_SECTION_RE = re.compile(
    r"\b(?:constraints?|pitfalls?|re-?plan\s+if|context|background|verified\s+environment|"
    r"pre-?verified|risks?|notes?|open\s+questions?|assumptions?)\b|"
    r"(?:注意事项|约束|背景|风险|前提|假设)",
    re.IGNORECASE,
)
_PLAN_STEP_HEADING_RE = re.compile(
    r"^#{1,6}\s+(?:(?:step|stage|phase)\s+\d+|\d+[.)、:：]|步骤\s*\d+)\s*[:：.—\-–)]*\s*(.+)$",
    re.IGNORECASE,
)
_PLAN_ANY_HEADING_RE = re.compile(r"^(#{2,4})\s+(.+)$")
_PLAN_ORDERED_ITEM_RE = re.compile(r"^\s*\d+[.)、]\s+(.+)$")
_PLAN_CHECKBOX_ITEM_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.+)$")
_VERIFY_CMD_RE = re.compile(
    r"\b(?:pytest|unittest|vitest|playwright|jest|mocha|npm\s+test|npm\s+run\s+(?:check|test|lint|build)|"
    r"pnpm\s+(?:test|check)|yarn\s+(?:test|check)|node\s+--check|bash\s+-n|python3?\s+-m\s+(?:unittest|pytest|py_compile)|"
    r"cargo\s+test|go\s+test|ruff|mypy|flake8|tsc)\b|--check\b|\bverify\b|\btest\b|\blint\b|\bbuild\b|"
    r"(?:测试|验证|检查|单测)",
    re.IGNORECASE,
)
_INSPECT_TOOL_NAMES = frozenset(
    {
        "read_file",
        "view_file",
        "list_dir",
        "find_by_name",
        "grep_search",
        "search_web",
        "list_resources",
        "read_resource",
        "sys_journal_read",
        "sys_session_list",
        "sys_session_get_info",
        "sys_session_get_history",
        "sys_agent_list",
        "sys_agent_get",
        "sys_project_list",
        "sys_scheduled_task_list",
        "sys_list_models",
        "sys_read_inbox",
        "patchmon_dashboard",
        "patchmon_hosts",
        "patchmon_active_runs",
        "patchmon_run_status",
        "notes_read",
        "notes_login",
        "wordpress_login",
        "cloudflare_zones",
        "uptime_monitors",
        "dufs_list",
        "search_emails",
        "read_email",
        "list_mailboxes",
        "browser_snapshot",
        "memory_list",
        "memory_get",
    }
)
_EDIT_TOOL_NAMES = frozenset(
    {
        "edit_file",
        "write_file",
        "replace_file_content",
        "multi_replace_file_content",
        "memory_write",
        "memory_delete",
        "notes_write",
    }
)
_WAIT_TOOL_NAMES = frozenset({"schedule", "manage_task", "swarm_wait"})
_PLANNING_META_TOOLS = frozenset(
    {
        "update_steps",
        "todowrite",
        "update_plan",
        "exit_plan_mode",
        "enter_plan_mode",
        "sys_journal_write_plan",
        "sys_journal_write_status",
    }
)
_MENTION_RE = re.compile(r"(?<![A-Za-z0-9_-])@([A-Za-z0-9_-]+)")
_BACKTICK_RE = re.compile(r"`[^`]*`")
_LEADING_MENTIONS_RE = re.compile(r"^\s*(?:@[A-Za-z0-9_-]+[\s,;:]*)+")
_VERIFY_ROLE_RE = re.compile(r"verif|qa|review|test|audit", re.IGNORECASE)
_UUID_TAIL_RE = re.compile(
    r"^(?P<role>.+?):(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,}|[A-Za-z0-9_-]{12,})$",
    re.IGNORECASE,
)
_BRIDGE_ID_LABEL_KEY = "omnigent.antigravity_native.bridge_id"
_STEP_STATUS_ALIASES = {
    "done": "done",
    "completed": "done",
    "complete": "done",
    "finished": "done",
    "in_progress": "in_progress",
    "running": "in_progress",
    "working": "in_progress",
    "active": "in_progress",
    "pending": "pending",
    "todo": "pending",
    "skipped": "skipped",
    "skip": "skipped",
    "failed": "failed",
    "error": "failed",
    "waiting": "waiting",
    "blocked": "blocked",
}


def _is_utility_member(name: str) -> bool:
    return (
        name == "monitor"
        or name.startswith("monitor-")
        or name == "narrator"
        or name.startswith("narrator-")
    )


def _normalize_step_status(raw: Any) -> str:
    if not isinstance(raw, str):
        return "pending"
    key = raw.strip().lower().replace("-", "_")
    return _STEP_STATUS_ALIASES.get(key, "pending")


def _post_target_mentions(post: dict[str, Any]) -> list[str]:
    """Extract intended @mention recipients, avoiding code-quoted mentions and brief body refs."""
    text = str(post.get("text") or "")
    if post.get("kind") == "brief":
        m = _LEADING_MENTIONS_RE.match(text)
        if m:
            return _MENTION_RE.findall(m.group(0))
    if "mentions" in post and not text:
        return [str(x) for x in (post.get("mentions") or []) if isinstance(x, str)]
    cleaned = _BACKTICK_RE.sub(" ", text)
    found = _MENTION_RE.findall(cleaned)
    if found or text:
        return found
    return [str(x) for x in (post.get("mentions") or []) if isinstance(x, str)]


def _classify_post_handoff(post: dict[str, Any]) -> tuple[str, str]:
    """Return ``(edge_label, workflow_kind)`` for a board post."""
    if post.get("kind") == "brief":
        return ("brief", "brief")
    text_lower = str(post.get("text") or "").lower()
    if "[verified]" in text_lower:
        return ("[verified]", "verified")
    if "[done]" in text_lower:
        return ("[done]", "done")
    if "[ready-for-review]" in text_lower:
        return ("[ready-for-review]", "review")
    if "[stall]" in text_lower:
        return ("[stall]", "stall")
    return ("message", "message")


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _truncate(text: str | None, limit: int = 140) -> str | None:
    if not text:
        return None
    compact = " ".join(text.split())
    if not compact:
        return None
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"


def _native_antigravity_root() -> Path:
    """Resolve the Omnigent Antigravity-native bridge directory dynamically."""
    data_dir = os.environ.get("OMNIGENT_DATA_DIR", "").strip()
    base = Path(data_dir).expanduser() if data_dir else (Path.home() / ".omnigent")
    return base / "antigravity-native"


def _bridge_dir_for_id(bridge_id: str) -> Path:
    digest = hashlib.sha256(bridge_id.encode("utf-8")).hexdigest()[:32]
    return _native_antigravity_root() / digest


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


def _candidate_brain_roots(conv: Any = None) -> list[Path]:
    """Return existing AGY brain directories in priority order, deduplicated."""
    roots: list[Path] = []
    seen: set[Path] = set()

    def _add(p: Path) -> None:
        try:
            resolved = p.resolve()
        except OSError:
            return
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            roots.append(resolved)

    if conv is not None:
        labels = getattr(conv, "labels", None) or {}
        bridge_id = labels.get(_BRIDGE_ID_LABEL_KEY) or getattr(conv, "id", None)
        if isinstance(bridge_id, str) and bridge_id:
            bdir = _bridge_dir_for_id(bridge_id)
            _add(bdir / "agy-home" / ".gemini" / "antigravity-cli" / "brain")

    _add(Path.home() / ".gemini" / "antigravity-cli" / "brain")

    native_root = _native_antigravity_root()
    if native_root.is_dir():
        candidates: list[tuple[float, Path]] = []
        try:
            with os.scandir(native_root) as entries:
                for entry in entries:
                    if not entry.is_dir():
                        continue
                    brain = Path(entry.path) / "agy-home" / ".gemini" / "antigravity-cli" / "brain"
                    if brain.is_dir():
                        try:
                            mtime = brain.stat().st_mtime
                        except OSError:
                            mtime = 0.0
                        candidates.append((mtime, brain))
        except OSError:
            pass
        candidates.sort(key=lambda item: item[0], reverse=True)
        for _, brain in candidates[:30]:
            _add(brain)

    return roots


def _read_tail_jsonl(path: Path, max_bytes: int = _TRANSCRIPT_TAIL_BYTES) -> list[dict[str, Any]]:
    """Read the tail of a JSONL file safely without loading huge transcripts."""
    if not path.is_file():
        return []
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                raw = f.read().decode("utf-8", errors="replace")
                nl = raw.find("\n")
                raw = raw[nl + 1 :] if nl >= 0 else ""
            else:
                raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []

    records: list[dict[str, Any]] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        if isinstance(obj, dict):
            records.append(obj)
    return records


def _format_tool_call_activity(call: dict[str, Any]) -> str:
    name = str(call.get("name") or "tool")
    args = call.get("args")
    detail = ""
    if isinstance(args, dict):
        for key in ("toolSummary", "Description", "Path", "CommandLine", "Prompt", "query", "Recipient"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                detail = val.strip()
                break
    elif isinstance(args, str) and args.strip():
        detail = args.strip()
    if detail:
        return _truncate(f"{name}: {detail}", 110) or name
    return name


def parse_transcript_member_state(
    transcript_path: Path,
    *,
    killed: bool = False,
    wake_mode: str | None = None,
) -> dict[str, Any]:
    """Derive member status, activity snippet, model, and step count from transcript.jsonl."""
    if killed:
        return {
            "status": "killed",
            "activity": None,
            "model": None,
            "step_count": 0,
            "updated_at": None,
        }

    records = _read_tail_jsonl(transcript_path)
    if not records:
        return {
            "status": "waiting",
            "activity": _tr(f"等待唤醒 ({wake_mode})", f"Waiting to wake ({wake_mode})") if wake_mode else _tr("等待中", "Waiting"),
            "model": None,
            "step_count": 0,
            "updated_at": None,
        }

    newest = records[-1]
    step_count = len(records)
    idx_val = newest.get("step_index")
    if isinstance(idx_val, int) and idx_val >= 0:
        step_count = idx_val + 1

    updated_at = newest.get("created_at") if isinstance(newest.get("created_at"), str) else None
    model: str | None = None
    for rec in reversed(records):
        if isinstance(rec.get("model"), str) and rec["model"]:
            model = rec["model"]
            break

    last_planner_idx = -1
    for i in range(len(records) - 1, -1, -1):
        if records[i].get("type") == "PLANNER_RESPONSE":
            last_planner_idx = i
            break

    status = "waiting"
    activity: str | None = None

    newest_type = newest.get("type")
    newest_status = str(newest.get("status") or "").upper()

    if newest_status == "RUNNING":
        status = "working"
        calls = newest.get("tool_calls")
        if isinstance(calls, list) and calls and isinstance(calls[-1], dict):
            activity = _format_tool_call_activity(calls[-1])
        else:
            activity = _tr("思考/执行中…", "Thinking/working…")
    elif newest_type == "USER_INPUT":
        status = "working"
        activity = _tr("处理新消息…", "Processing new messages…")
    elif last_planner_idx >= 0:
        planner = records[last_planner_idx]
        calls = planner.get("tool_calls")
        after_steps = records[last_planner_idx + 1 :]
        if isinstance(calls, list) and calls:
            call_names = [
                str(c.get("name") or "") for c in calls if isinstance(c, dict)
            ]
            if "swarm_wait" in call_names and any(
                str(s.get("status") or "").upper() == "DONE" for s in after_steps
            ):
                status = "waiting"
                activity = _tr("等待消息板通知 (swarm_wait)", "Waiting for board notification (swarm_wait)")
            elif len(after_steps) < len(calls) or any(
                str(s.get("status") or "").upper() == "RUNNING" for s in after_steps
            ):
                status = "working"
                last_call = calls[-1] if isinstance(calls[-1], dict) else {}
                activity = _format_tool_call_activity(last_call)
            else:
                status = "waiting"
                last_call = calls[-1] if isinstance(calls[-1], dict) else {}
                activity = _format_tool_call_activity(last_call)
        else:
            content = planner.get("content")
            if isinstance(content, str) and content.strip():
                activity = _truncate(content, 120)
            status = "waiting"
    else:
        content = newest.get("content")
        if isinstance(content, str) and content.strip():
            activity = _truncate(content, 120)

    return {
        "status": status,
        "activity": activity,
        "model": model,
        "step_count": step_count,
        "updated_at": updated_at,
    }


def parse_native_swarm_dir(swarm_dir: Path, brain_root: Path) -> dict[str, Any] | None:
    """Parse ``plan.json``, ``members.json``, ``board.jsonl`` and member transcripts."""
    plan_path = swarm_dir / "plan.json"
    members_path = swarm_dir / "members.json"
    board_path = swarm_dir / "board.jsonl"
    if not (plan_path.is_file() or members_path.is_file() or board_path.is_file()):
        return None

    plan_data: dict[str, Any] = {}
    if plan_path.is_file():
        try:
            loaded = json.loads(plan_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                plan_data = loaded
        except (OSError, ValueError):
            pass

    members_data: dict[str, Any] = {}
    if members_path.is_file():
        try:
            loaded = json.loads(members_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                members_data = loaded
        except (OSError, ValueError):
            pass

    all_posts: list[dict[str, Any]] = []
    board_head_seq = 0
    if board_path.is_file():
        try:
            for line in board_path.read_text(encoding="utf-8", errors="replace").splitlines():
                s = line.strip()
                if not s:
                    continue
                try:
                    post = json.loads(s)
                except ValueError:
                    continue
                if not isinstance(post, dict):
                    continue
                seq = post.get("seq")
                if isinstance(seq, int) and seq > board_head_seq:
                    board_head_seq = seq
                elif not isinstance(seq, int):
                    board_head_seq += 1
                    seq = board_head_seq
                text = str(post.get("text") or "")
                kind_raw = post.get("kind")
                kind = str(kind_raw).strip() if isinstance(kind_raw, str) and kind_raw.strip() else None
                all_posts.append(
                    {
                        "seq": seq,
                        "agent": str(post.get("agent") or "unknown"),
                        "text": text,
                        "time": post.get("time"),
                        "kind": kind,
                        "mentions": _MENTION_RE.findall(text),
                    }
                )
        except OSError:
            pass

    last_assigned_seq: dict[str, int] = {}
    last_done_seq: dict[str, int] = {}
    latest_brief: dict[str, str] = {}
    last_activity_seq = 0
    last_coord_done_seq = 0

    for post in all_posts:
        seq = int(post["seq"])
        agent = str(post["agent"])
        text = str(post["text"])
        kind = post.get("kind")
        mentions = _post_target_mentions(post)
        raw_mentions: list[str] = list(post.get("mentions") or [])
        text_lower = text.lower()

        if agent == "coordinator" and not raw_mentions and "[done]" in text_lower:
            if seq > last_coord_done_seq:
                last_coord_done_seq = seq
        elif agent != "coordinator" or raw_mentions:
            if seq > last_activity_seq:
                last_activity_seq = seq

        if "[done]" in text_lower or "[verified]" in text_lower:
            if seq > last_done_seq.get(agent, 0):
                last_done_seq[agent] = seq

        for target in mentions:
            if target == "all":
                continue
            if kind == "brief" or target != agent:
                if seq > last_assigned_seq.get(target, 0):
                    last_assigned_seq[target] = seq
            if kind == "brief":
                snippet = _truncate(text, 120)
                if snippet:
                    latest_brief[target] = snippet

    coordinator_done = last_coord_done_seq > 0 and last_coord_done_seq > last_activity_seq

    tasks_map = plan_data.get("tasks") if isinstance(plan_data.get("tasks"), dict) else {}
    raw_members = members_data.get("members") if isinstance(members_data.get("members"), dict) else {}

    parsed_members: list[dict[str, Any]] = []
    counts = {"working": 0, "waiting": 0, "killed": 0, "total": 0}

    for name, info in raw_members.items():
        if not isinstance(info, dict):
            continue
        name_str = str(name)
        role_str = str(info.get("role") or "worker")
        killed = bool(info.get("killed"))
        wake_mode = info.get("wake_mode") if isinstance(info.get("wake_mode"), str) else None
        member_conv_id = (
            info.get("conversation_id") if isinstance(info.get("conversation_id"), str) else None
        )
        t_state: dict[str, Any] = {
            "status": "killed" if killed else "waiting",
            "activity": None,
            "model": None,
            "step_count": 0,
            "updated_at": None,
        }
        if member_conv_id:
            t_path = (
                brain_root / member_conv_id / ".system_generated" / "logs" / "transcript.jsonl"
            )
            t_state = parse_transcript_member_state(
                t_path, killed=killed, wake_mode=wake_mode
            )

        status = t_state["status"]
        counts["total"] += 1
        if status in counts:
            counts[status] += 1

        last_read_seq = info.get("last_read_seq")
        unread = (
            0
            if killed
            else (
                max(0, board_head_seq - last_read_seq)
                if isinstance(last_read_seq, int)
                else 0
            )
        )
        added_by = (
            info.get("added_by").strip()
            if isinstance(info.get("added_by"), str) and info.get("added_by").strip()
            else None
        )
        is_coord = role_str == "coordinator" or name_str == "coordinator"
        completed_work = (
            coordinator_done
            if is_coord
            else (killed or last_done_seq.get(name_str, 0) > last_assigned_seq.get(name_str, 0))
        )
        raw_task = tasks_map.get(name)
        task_text = (
            raw_task
            if isinstance(raw_task, str) and raw_task.strip()
            else latest_brief.get(name_str)
        )

        parsed_members.append(
            {
                "name": name_str,
                "role": role_str,
                "conversation_id": member_conv_id,
                "model": info.get("model") or t_state.get("model"),
                "status": status,
                "wake_mode": wake_mode,
                "task": task_text,
                "activity": t_state.get("activity"),
                "step_count": t_state.get("step_count", 0),
                "updated_at": t_state.get("updated_at"),
                "unread": unread,
                "completed_work": completed_work,
                "assigned": last_assigned_seq.get(name_str, 0) > 0,
                "added_by": added_by,
                "is_utility": _is_utility_member(name_str),
            }
        )

    goal_raw = plan_data.get("goal") if isinstance(plan_data.get("goal"), dict) else {}
    threads_raw = plan_data.get("threads") if isinstance(plan_data.get("threads"), list) else []
    threads: list[dict[str, Any]] = []
    for t in threads_raw:
        if not isinstance(t, dict):
            continue
        threads.append(
            {
                "id": str(t.get("id") or ""),
                "title": str(t.get("title") or ""),
                "goal": str(t.get("goal") or ""),
                "tasks": [str(x) for x in (t.get("tasks") or []) if isinstance(x, str)],
            }
        )

    return {
        "coordinator_conv_id": swarm_dir.parent.parent.name,
        "title": members_data.get("title") or goal_raw.get("title") or "Native Swarm",
        "goal": {
            "title": goal_raw.get("title"),
            "line": goal_raw.get("line"),
        },
        "threads": threads,
        "members": parsed_members,
        "counts": counts,
        "board": all_posts[-_BOARD_TAIL_LIMIT:],
        "board_total": len(all_posts),
        "coordinator_done": coordinator_done,
    }


def _find_native_swarm_for_conversation(
    conv: Any,
    *,
    brain_roots: list[Path] | None = None,
) -> dict[str, Any] | None:
    """Locate a native AGY swarm owned by or including *conv*."""
    roots = brain_roots if brain_roots is not None else _candidate_brain_roots(conv)
    labels = getattr(conv, "labels", None) or {}
    candidates: list[str] = []
    for val in (
        getattr(conv, "external_session_id", None),
        labels.get("omnigent.antigravity_native.subagent_cascade_id"),
        getattr(conv, "id", None),
    ):
        if isinstance(val, str) and val and val not in candidates:
            candidates.append(val)

    for root in roots:
        for cid in candidates:
            swarm_dir = root / cid / ".system_generated" / "swarm"
            if swarm_dir.is_dir():
                parsed = parse_native_swarm_dir(swarm_dir, root)
                if parsed is not None:
                    return parsed

    for root in roots:
        swarm_dirs: list[tuple[float, Path]] = []
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if not entry.is_dir():
                        continue
                    sdir = Path(entry.path) / ".system_generated" / "swarm"
                    mfile = sdir / "members.json"
                    if mfile.is_file():
                        try:
                            swarm_dirs.append((mfile.stat().st_mtime, sdir))
                        except OSError:
                            pass
        except OSError:
            continue
        swarm_dirs.sort(key=lambda item: item[0], reverse=True)
        for _, sdir in swarm_dirs[:20]:
            try:
                mdata = json.loads((sdir / "members.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            members = mdata.get("members") if isinstance(mdata, dict) else None
            if not isinstance(members, dict):
                continue
            for minfo in members.values():
                if isinstance(minfo, dict) and minfo.get("conversation_id") in candidates:
                    parsed = parse_native_swarm_dir(sdir, root)
                    if parsed is not None:
                        return parsed

    return None


def _subagent_role_and_type(conv: Any) -> tuple[str, str | None]:
    labels = getattr(conv, "labels", None) or {}
    role = (
        labels.get("omnigent.antigravity_native.agent_role")
        or labels.get("omnigent.codex_native.agent_nickname")
    )
    title = getattr(conv, "title", None)
    sub_agent_name = getattr(conv, "sub_agent_name", None)
    if not role and title:
        m = _UUID_TAIL_RE.match(title.strip())
        if m:
            role = m.group("role").strip()
        else:
            role = title.strip()
    if not role:
        role = sub_agent_name or "Subagent"

    agent_type = (
        labels.get("omnigent.antigravity_native.agent_type")
        or sub_agent_name
    )
    return role, agent_type


def _subagent_status(conv: Any, now_epoch: float) -> str:
    labels = getattr(conv, "labels", None) or {}
    live_status = getattr(conv, "live_status", None)
    if live_status in ("running", "launching") or getattr(conv, "background_work_running", False):
        return "working"
    if (
        live_status == "waiting"
        or bool(getattr(conv, "blocked_on", None))
        or (getattr(conv, "pending_elicitation_count", 0) or 0) > 0
    ):
        return "blocked"
    if live_status == "failed" or bool(labels.get("omnigent.latest_activity_error")):
        return "failed"
    updated_at = getattr(conv, "updated_at", 0)
    if labels.get("omnigent.closed") == "true" or (
        live_status is None and (now_epoch - float(updated_at or 0)) > 120
    ):
        return "done"
    return "waiting"


def _subagent_model_and_usage(conv: Any) -> tuple[str | None, float | None, int | None]:
    raw_usage = getattr(conv, "session_usage", None)
    usage = raw_usage if isinstance(raw_usage, dict) else {}
    cost_usd: float | None = None
    if "total_cost_usd" in usage:
        try:
            cost_usd = float(usage["total_cost_usd"])
        except (TypeError, ValueError):
            cost_usd = None
    total_tokens: int | None = None
    if "total_tokens" in usage:
        try:
            total_tokens = int(usage["total_tokens"])
        except (TypeError, ValueError):
            total_tokens = None

    model = getattr(conv, "reported_model", None) or getattr(conv, "model_override", None)
    if not model:
        by_model = usage.get("by_model")
        if isinstance(by_model, dict) and by_model:
            model = str(next(iter(by_model.keys())))
    return model, cost_usd, total_tokens


def _item_type_and_data(item: Any) -> tuple[str, dict[str, Any]]:
    if isinstance(item, dict):
        idata = item.get("data")
        if hasattr(idata, "model_dump"):
            idata = idata.model_dump()
        return str(item.get("type") or ""), idata if isinstance(idata, dict) else {}
    itype = str(getattr(item, "type", "") or "")
    idata = getattr(item, "data", None)
    if hasattr(idata, "model_dump"):
        idata = idata.model_dump()
    elif idata is not None and not isinstance(idata, dict) and hasattr(idata, "__dict__"):
        idata = dict(vars(idata))
    return itype, idata if isinstance(idata, dict) else {}


def _extract_message_text(data: dict[str, Any]) -> str | None:
    content = data.get("content")
    if isinstance(content, str):
        return _truncate(content, 160)
    if isinstance(content, list):
        parts: list[str] = []
        for blk in content:
            if isinstance(blk, dict):
                txt = blk.get("text")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
            elif isinstance(blk, str) and blk.strip():
                parts.append(blk.strip())
        if parts:
            return _truncate(" ".join(parts), 160)
    return None


def _summarize_item_activity(item: Any) -> str | None:
    itype, data = _item_type_and_data(item)
    if itype == "function_call":
        name = str(data.get("name") or "tool")
        args = data.get("arguments")
        detail = ""
        if isinstance(args, str) and args.strip():
            try:
                parsed = json.loads(args)
                if isinstance(parsed, dict):
                    args = parsed
            except ValueError:
                detail = args.strip()
        if isinstance(args, dict):
            for key in ("toolSummary", "Description", "Path", "CommandLine", "Prompt", "query"):
                val = args.get(key)
                if isinstance(val, str) and val.strip():
                    detail = val.strip()
                    break
        return _truncate(f"{name}: {detail}" if detail else name, 120)
    if itype == "message":
        return _extract_message_text(data)
    if itype == "function_call_output":
        out = data.get("output")
        if isinstance(out, str) and out.strip():
            return _truncate(out, 120)
    return None


def _batch_get_conversations(conversation_store: Any, ids: list[str]) -> dict[str, Any]:
    if not ids:
        return {}
    getter = getattr(conversation_store, "get_conversations", None)
    if callable(getter):
        try:
            res = getter(ids)
            if isinstance(res, dict):
                return res
        except Exception:
            pass
    out: dict[str, Any] = {}
    for cid in ids:
        conv = conversation_store.get_conversation(cid)
        if conv is not None:
            out[cid] = conv
    return out


def build_subagent_tree(conversation_store: Any, root: Any) -> dict[str, Any]:
    """Build the parent -> subagent division-of-labor tree from ConversationStore."""
    now_epoch = time.time()
    frontier = [root.id]
    seen: set[str] = {root.id}
    ordered_children: list[tuple[Any, int]] = []

    for depth in range(1, _MAX_TREE_DEPTH + 1):
        if not frontier or len(ordered_children) >= _MAX_TREE_CHILDREN:
            break
        try:
            child_map = conversation_store.list_child_conversation_ids_by_parent(frontier)
        except Exception:
            break
        next_ids: list[str] = []
        for pid in frontier:
            for cid in child_map.get(pid, []):
                if cid not in seen:
                    seen.add(cid)
                    next_ids.append(cid)
                    if len(ordered_children) + len(next_ids) >= _MAX_TREE_CHILDREN:
                        break
            if len(ordered_children) + len(next_ids) >= _MAX_TREE_CHILDREN:
                break
        if not next_ids:
            break
        loaded = _batch_get_conversations(conversation_store, next_ids)
        next_frontier: list[str] = []
        for cid in next_ids:
            child = loaded.get(cid)
            if child is not None:
                ordered_children.append((child, depth))
                next_frontier.append(cid)
        frontier = next_frontier

    counts = {"working": 0, "blocked": 0, "waiting": 0, "done": 0, "failed": 0, "total": 0}
    subagents: list[dict[str, Any]] = []

    for child, depth in ordered_children:
        child_labels = getattr(child, "labels", None) or {}
        role, agent_type = _subagent_role_and_type(child)
        status = _subagent_status(child, now_epoch)
        counts["total"] += 1
        counts[status] += 1

        model, cost_usd, total_tokens = _subagent_model_and_usage(child)
        task_summary = _truncate(getattr(child, "task_summary", None), 140)
        latest_activity: str | None = None

        try:
            desc_items = conversation_store.list_items(child.id, limit=3, order="desc").data
            for it in desc_items:
                summary = _summarize_item_activity(it)
                if summary:
                    latest_activity = summary
                    break
            if not task_summary:
                asc_items = conversation_store.list_items(child.id, limit=2, order="asc").data
                for it in asc_items:
                    itype, data = _item_type_and_data(it)
                    if itype == "message" and data.get("role") == "user":
                        task_summary = _extract_message_text(data)
                        if task_summary:
                            break
        except Exception:
            pass

        subagents.append(
            {
                "id": child.id,
                "parent_id": getattr(child, "parent_conversation_id", None),
                "external_session_id": getattr(child, "external_session_id", None),
                "cascade_id": child_labels.get("omnigent.antigravity_native.subagent_cascade_id"),
                "depth": depth,
                "role": role,
                "agent_type": agent_type,
                "status": status,
                "live_status": getattr(child, "live_status", None),
                "blocked_on": getattr(child, "blocked_on", None),
                "task_summary": task_summary,
                "latest_activity": latest_activity,
                "model": model,
                "cost_usd": cost_usd,
                "total_tokens": total_tokens,
                "updated_at": getattr(child, "updated_at", None),
                "created_at": getattr(child, "created_at", None),
            }
        )

    status_rank = {"working": 0, "blocked": 1, "waiting": 2, "failed": 3, "done": 4}
    subagents.sort(
        key=lambda item: (
            status_rank.get(item["status"], 9),
            -(item.get("updated_at") or 0),
        )
    )

    root_labels = getattr(root, "labels", None) or {}
    root_model, root_cost, _ = _subagent_model_and_usage(root)
    return {
        "root": {
            "id": root.id,
            "external_session_id": getattr(root, "external_session_id", None),
            "cascade_id": root_labels.get("omnigent.antigravity_native.subagent_cascade_id"),
            "title": getattr(root, "title", None) or "Untitled",
            "model": root_model,
            "cost_usd": root_cost,
            "live_status": getattr(root, "live_status", None),
            "updated_at": getattr(root, "updated_at", None),
        },
        "subagents": subagents,
        "counts": counts,
    }


def _index_native_swarms(brain_roots: list[Path]) -> dict[str, tuple[Path, Path]]:
    """Index native swarm directories by coordinator/member conversation id in one pass."""
    index: dict[str, tuple[Path, Path]] = {}
    for root in brain_roots:
        swarm_dirs: list[tuple[float, Path]] = []
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if not entry.is_dir():
                        continue
                    sdir = Path(entry.path) / ".system_generated" / "swarm"
                    if not sdir.is_dir():
                        continue
                    mfile = sdir / "members.json"
                    pfile = sdir / "plan.json"
                    target = mfile if mfile.is_file() else pfile if pfile.is_file() else None
                    if target is not None:
                        try:
                            swarm_dirs.append((target.stat().st_mtime, sdir))
                        except OSError:
                            pass
        except OSError:
            continue
        swarm_dirs.sort(key=lambda item: item[0], reverse=True)
        for _, sdir in swarm_dirs[:25]:
            coord_id = sdir.parent.parent.name
            if coord_id not in index:
                index[coord_id] = (sdir, root)
            mfile = sdir / "members.json"
            if mfile.is_file():
                try:
                    mdata = json.loads(mfile.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                members = mdata.get("members") if isinstance(mdata, dict) else None
                if isinstance(members, dict):
                    for minfo in members.values():
                        if isinstance(minfo, dict):
                            mcid = minfo.get("conversation_id")
                            if isinstance(mcid, str) and mcid and mcid not in index:
                                index[mcid] = (sdir, root)
    return index


def build_global_swarm_overview(
    conversation_store: Any,
    user_id: str | None,
) -> list[dict[str, Any]]:
    """List recent sessions with active or historical swarms/subagents."""
    now_epoch = time.time()
    page = conversation_store.list_conversations(
        limit=40,
        accessible_by=user_id,
        order="desc",
        sort_by="updated_at",
    )
    roots = list(page.data)
    if not roots:
        return []

    root_ids = [r.id for r in roots]
    try:
        child_map = conversation_store.list_child_conversation_ids_by_parent(root_ids)
    except Exception:
        child_map = {}

    all_child_ids: list[str] = []
    for rid in root_ids:
        all_child_ids.extend(child_map.get(rid, []))
    loaded_children = _batch_get_conversations(conversation_store, all_child_ids)

    brain_roots = _candidate_brain_roots()
    swarm_index = _index_native_swarms(brain_roots)
    parsed_cache: dict[Path, dict[str, Any] | None] = {}
    sessions: list[dict[str, Any]] = []

    for root in roots:
        cids = child_map.get(root.id, [])
        labels = getattr(root, "labels", None) or {}
        native_swarm: dict[str, Any] | None = None
        for cand in (
            getattr(root, "external_session_id", None),
            labels.get("omnigent.antigravity_native.subagent_cascade_id"),
            root.id,
        ):
            if isinstance(cand, str) and cand in swarm_index:
                sdir, broot = swarm_index[cand]
                if sdir not in parsed_cache:
                    parsed_cache[sdir] = parse_native_swarm_dir(sdir, broot)
                native_swarm = parsed_cache[sdir]
                if native_swarm is not None:
                    break
        if not cids and native_swarm is None:
            title = getattr(root, "title", None)
            live_st = getattr(root, "live_status", None)
            if not (isinstance(title, str) and title.strip()) and not live_st:
                continue
            model, _, _ = _subagent_model_and_usage(root)
            sessions.append(
                {
                    "id": root.id,
                    "title": (title.strip() if isinstance(title, str) and title.strip() else None) or "Untitled",
                    "mode": "single",
                    "active_count": 1 if live_st in ("running", "launching") else 0,
                    "total_count": 0,
                    "preview_roles": [model] if model else [],
                    "updated_at": getattr(root, "updated_at", None),
                    "swarm_title": None,
                }
            )
            continue

        active_count = 0
        total_count = 0
        preview_roles: list[str] = []
        seen_roles: set[str] = set()

        for cid in cids:
            child = loaded_children.get(cid)
            if child is None:
                continue
            total_count += 1
            st = _subagent_status(child, now_epoch)
            if st in ("working", "blocked", "waiting"):
                active_count += 1
            role, _ = _subagent_role_and_type(child)
            if role and role not in seen_roles and len(preview_roles) < 4:
                seen_roles.add(role)
                preview_roles.append(role)

        if native_swarm is not None:
            sc = native_swarm.get("counts") or {}
            active_count += int(sc.get("working", 0))
            total_count += int(sc.get("total", 0))
            for m in native_swarm.get("members") or []:
                mname = str(m.get("name") or "")
                if mname and mname not in seen_roles and len(preview_roles) < 4:
                    seen_roles.add(mname)
                    preview_roles.append(mname)

        if native_swarm is not None and cids:
            mode = "both"
        elif native_swarm is not None:
            mode = "swarm"
        else:
            mode = "subagents"

        sessions.append(
            {
                "id": root.id,
                "title": getattr(root, "title", None) or "Untitled",
                "mode": mode,
                "active_count": active_count,
                "total_count": total_count,
                "preview_roles": preview_roles,
                "updated_at": getattr(root, "updated_at", None),
                "swarm_title": native_swarm.get("title") if native_swarm else None,
            }
        )

    sessions.sort(
        key=lambda item: (
            0 if item["active_count"] > 0 else 1,
            -(item.get("updated_at") or 0),
        )
    )
    return sessions[:15]


def _parse_fc_args(raw_args: Any) -> dict[str, Any] | None:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        s = raw_args.strip()
        if not s:
            return None
        try:
            parsed = json.loads(s)
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return None


def _normalize_tool_name(name: str) -> str:
    raw = str(name or "").strip()
    if raw.startswith("mcp__"):
        parts = raw.split("__", 2)
        if len(parts) == 3 and parts[2]:
            return parts[2]
    return raw


def _extract_checklist_from_call(name: str, raw_args: Any) -> list[dict[str, str]] | None:
    norm = _normalize_tool_name(name).lower()
    if norm not in ("update_steps", "todowrite", "update_plan"):
        return None
    args = _parse_fc_args(raw_args)
    if args is None:
        return None
    raw_items: Any = None
    if norm == "update_steps":
        raw_items = args.get("steps")
    elif norm == "todowrite":
        raw_items = args.get("todos")
    elif norm == "update_plan":
        raw_items = args.get("plan")
    if isinstance(raw_items, str):
        try:
            raw_items = json.loads(raw_items)
        except ValueError:
            return None
    if not isinstance(raw_items, list):
        return None
    parsed: list[dict[str, str]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = item.get("title") or item.get("content") or item.get("step")
        if not isinstance(title, str) or not title.strip():
            continue
        parsed.append(
            {
                "title": title.strip(),
                "status": _normalize_step_status(item.get("status")),
            }
        )
    return parsed or None


def extract_latest_update_steps(
    brain_roots: list[Path],
    candidate_ids: list[str],
    *,
    conversation_store: Any = None,
    root_conv_id: str | None = None,
) -> list[dict[str, str]] | None:
    """Extract the latest checklist (``update_steps``/``TodoWrite``/``update_plan``)."""
    if conversation_store is not None and root_conv_id:
        try:
            items = list(reversed(conversation_store.list_items(root_conv_id, limit=_SINGLE_TIMELINE_ITEM_LIMIT, order="desc").data))
            for it in reversed(items):
                itype, data = _item_type_and_data(it)
                if itype != "function_call":
                    continue
                parsed = _extract_checklist_from_call(
                    str(data.get("name") or ""),
                    data.get("arguments"),
                )
                if parsed:
                    return parsed
        except Exception:
            pass

    for broot in brain_roots:
        for cid in candidate_ids:
            if not cid:
                continue
            logs_dir = broot / cid / ".system_generated" / "logs"
            for fname, max_bytes in (
                ("transcript_full.jsonl", _FULL_STEPS_TAIL_BYTES),
                ("transcript.jsonl", _STEPS_TAIL_BYTES),
            ):
                tpath = logs_dir / fname
                if not tpath.is_file():
                    continue
                records = _read_tail_jsonl(tpath, max_bytes=max_bytes)
                for rec in reversed(records):
                    if rec.get("type") != "PLANNER_RESPONSE":
                        continue
                    calls = rec.get("tool_calls")
                    if not isinstance(calls, list):
                        continue
                    for call in reversed(calls):
                        if not isinstance(call, dict):
                            continue
                        parsed = _extract_checklist_from_call(
                            str(call.get("name") or ""),
                            call.get("args"),
                        )
                        if parsed:
                            return parsed
    return None


def _clean_markdown_title(text: str) -> str:
    cleaned = re.sub(r"`([^`]*)`", r"\1", text.strip())
    cleaned = re.sub(r"\*\*([^*]+)\*\*|__([^_]+)__", r"\1\2", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :-–—")
    return _truncate(cleaned, 90) or cleaned


def parse_plan_markdown_steps(plan_text: str) -> list[dict[str, str]]:
    """Parse structured steps from an ``exit_plan_mode`` Markdown plan."""
    if not isinstance(plan_text, str) or not plan_text.strip():
        return []

    lines = plan_text.splitlines()
    filtered_lines: list[str] = []
    in_fence = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            filtered_lines.append(line)

    # Pass 1: Step headings (e.g., "### Step 1: Title" / "## 1. Title" / "### 步骤 1：Title")
    step_headings: list[dict[str, Any]] = []
    skip_level: int | None = None
    active_step: dict[str, Any] | None = None

    for raw in filtered_lines:
        stripped = raw.strip()
        hm = _PLAN_ANY_HEADING_RE.match(stripped) or re.match(r"^(#)\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            htitle = hm.group(2).strip()
            sm = _PLAN_STEP_HEADING_RE.match(stripped)
            if sm:
                skip_level = None
                active_step = {"title": _clean_markdown_title(sm.group(1)), "detail": None, "status": "pending"}
                step_headings.append(active_step)
                continue
            if skip_level is not None and lvl <= skip_level:
                skip_level = None
            if _PLAN_SKIP_SECTION_RE.search(htitle):
                skip_level = lvl
                active_step = None
                continue
            if skip_level is not None:
                continue
            active_step = None
            continue

        if skip_level is not None or active_step is None or not stripped:
            continue
        if active_step["detail"] is None:
            bullet = re.sub(r"^\s*(?:[-*]|\d+[.)])\s+", "", stripped)
            if bullet:
                active_step["detail"] = _truncate(_clean_markdown_title(bullet), 110)

    if len(step_headings) >= 1:
        return [
            {
                "title": s["title"],
                **({"detail": s["detail"]} if s["detail"] else {}),
                "status": s["status"],
            }
            for s in step_headings[:12]
        ]

    # Pass 2: Ordered items or checkboxes outside skipped sections
    list_steps: list[dict[str, str]] = []
    generic_headings: list[dict[str, str]] = []
    skip_level = None
    for raw in filtered_lines:
        stripped = raw.strip()
        hm = _PLAN_ANY_HEADING_RE.match(stripped) or re.match(r"^(#)\s+(.+)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            htitle = hm.group(2).strip()
            if skip_level is not None and lvl <= skip_level:
                skip_level = None
            if _PLAN_SKIP_SECTION_RE.search(htitle):
                skip_level = lvl
                continue
            if skip_level is not None:
                continue
            if 2 <= lvl <= 3:
                generic_headings.append({"title": _clean_markdown_title(htitle), "status": "pending"})
            continue

        if skip_level is not None or not stripped:
            continue
        cb = _PLAN_CHECKBOX_ITEM_RE.match(raw)
        if cb:
            mark = cb.group(1).lower()
            list_steps.append(
                {
                    "title": _clean_markdown_title(cb.group(2)),
                    "status": "done" if mark == "x" else "pending",
                }
            )
            continue
        if not raw.startswith((" ", "\t")):
            om = _PLAN_ORDERED_ITEM_RE.match(raw)
            if om:
                list_steps.append({"title": _clean_markdown_title(om.group(1)), "status": "pending"})

    if len(list_steps) >= 2:
        return list_steps[:12]
    if 2 <= len(generic_headings) <= 12:
        return generic_headings
    if list_steps:
        return list_steps[:12]
    return generic_headings[:12]


def _swarm_group_status(
    members: list[dict[str, Any]],
    mentioned_names: set[str],
) -> str:
    """Compute stage status for a group of swarm members (filtering utility members)."""
    non_util = [
        m for m in members if not (m.get("is_utility") or _is_utility_member(str(m.get("name") or "")))
    ]
    check = non_util if non_util else members
    if not check:
        return "pending"
    if any(m.get("status") == "failed" for m in check):
        return "failed"
    if any(m.get("status") == "working" for m in check):
        return "in_progress"
    if all(m.get("status") == "killed" or bool(m.get("completed_work")) for m in check):
        return "done"
    if any(
        int(m.get("step_count") or 0) > 0
        or bool(m.get("assigned"))
        or str(m.get("name") or "") in mentioned_names
        for m in check
    ):
        return "waiting"
    return "pending"


def _board_mentioned_names(native_swarm: dict[str, Any] | None) -> set[str]:
    if not native_swarm:
        return set()
    mentioned: set[str] = set()
    for post in native_swarm.get("board") or []:
        if not isinstance(post, dict):
            continue
        agent = str(post.get("agent") or "")
        kind = post.get("kind")
        for target in _post_target_mentions(post):
            if isinstance(target, str) and target != "all" and (kind == "brief" or target != agent):
                mentioned.add(target)
    return mentioned


def _build_om_session_map(subagent_tree: dict[str, Any] | None) -> dict[str, str]:
    """Map Omnigent, external, and cascade IDs to canonical Omnigent ConversationStore IDs."""
    mapping: dict[str, str] = {}
    if not subagent_tree:
        return mapping
    root_info = subagent_tree.get("root") or {}
    root_id = str(root_info.get("id") or "")
    if root_id:
        for cand in (root_id, root_info.get("external_session_id"), root_info.get("cascade_id")):
            if isinstance(cand, str) and cand:
                mapping[cand] = root_id
    for s in subagent_tree.get("subagents") or []:
        sid = str(s.get("id") or "")
        if not sid:
            continue
        for cand in (sid, s.get("external_session_id"), s.get("cascade_id")):
            if isinstance(cand, str) and cand:
                mapping[cand] = sid
    return mapping


def build_org_chart(
    native_swarm: dict[str, Any] | None,
    subagent_tree: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Build the unified hierarchical Organization Chart + board handoff edges."""
    subagents = list((subagent_tree or {}).get("subagents") or [])
    if native_swarm is None and not subagents:
        return None

    root_info = dict((subagent_tree or {}).get("root") or {})
    om_session_map = _build_om_session_map(subagent_tree)
    nodes: list[dict[str, Any]] = []
    node_ids: set[str] = set()
    mentioned_names = _board_mentioned_names(native_swarm)

    if native_swarm is not None:
        root_id = "coordinator"
        members = list(native_swarm.get("members") or [])
        coord_member = next(
            (m for m in members if m.get("role") == "coordinator" or m.get("name") == "coordinator"),
            None,
        )
        coord_done = bool(native_swarm.get("coordinator_done"))
        if coord_done:
            coord_status = "done"
        elif coord_member is not None:
            coord_status = str(coord_member.get("status") or "waiting")
        elif root_info.get("live_status") in ("running", "launching"):
            coord_status = "working"
        else:
            coord_status = "waiting"

        coord_raw_cid = (coord_member or {}).get("conversation_id") or native_swarm.get("coordinator_conv_id")
        goal = native_swarm.get("goal") if isinstance(native_swarm.get("goal"), dict) else {}
        root_node = {
            "id": root_id,
            "parent_id": None,
            "name": "Coordinator",
            "subtitle": native_swarm.get("title") or root_info.get("title") or "Native Swarm",
            "kind": "coordinator",
            "status": coord_status,
            "completed_work": coord_done,
            "task": _truncate(goal.get("line") or goal.get("title"), 120),
            "activity": _truncate((coord_member or {}).get("activity"), 120),
            "model": (coord_member or {}).get("model") or root_info.get("model"),
            "unread": int((coord_member or {}).get("unread") or 0),
            "step_count": int((coord_member or {}).get("step_count") or 0),
            "session_id": root_info.get("id") or om_session_map.get(str(coord_raw_cid or "")),
            "swarm_member": "coordinator" if coord_member is not None else None,
            "has_transcript": bool(coord_raw_cid),
        }
        nodes.append(root_node)
        node_ids.add(root_id)

        non_coord_members = [
            m
            for m in members
            if not (m.get("role") == "coordinator" or m.get("name") == "coordinator")
        ]
        member_by_name = {str(m.get("name") or ""): m for m in non_coord_members if m.get("name")}
        assigned_to_thread: dict[str, str] = {}

        for idx, t in enumerate(native_swarm.get("threads") or [], start=1):
            if not isinstance(t, dict):
                continue
            tid = str(t.get("id") or f"t-{idx}").strip() or f"t-{idx}"
            thread_node_id = f"thread:{tid}"
            if thread_node_id in node_ids:
                thread_node_id = f"thread:{tid}-{idx}"

            thread_members: list[dict[str, Any]] = []
            for mname in t.get("tasks") or []:
                if isinstance(mname, str) and mname in member_by_name and mname not in assigned_to_thread:
                    assigned_to_thread[mname] = thread_node_id
                    thread_members.append(member_by_name[mname])

            stage_status = _swarm_group_status(thread_members, mentioned_names)
            thread_status = "working" if stage_status == "in_progress" else stage_status
            non_util_members = [
                m
                for m in thread_members
                if not (m.get("is_utility") or _is_utility_member(str(m.get("name") or "")))
            ]
            total_cnt = len(non_util_members)
            done_cnt = sum(
                1
                for m in non_util_members
                if m.get("status") != "working"
                and (m.get("status") in ("killed", "done") or bool(m.get("completed_work")))
            )
            thread_subtitle = (
                _tr(f"{done_cnt}/{total_cnt} 已完成", f"{done_cnt}/{total_cnt} done")
                if total_cnt > 0
                else _truncate(t.get("goal"), 80)
            )
            unread_src = non_util_members if non_util_members else thread_members
            thread_unread = (
                0
                if thread_status == "done"
                else sum(
                    int(m.get("unread") or 0)
                    for m in unread_src
                    if m.get("status") not in ("killed", "done")
                    and not (m.get("status") != "working" and bool(m.get("completed_work")))
                )
            )

            nodes.append(
                {
                    "id": thread_node_id,
                    "parent_id": root_id,
                    "name": str(t.get("title") or tid),
                    "subtitle": thread_subtitle,
                    "kind": "thread",
                    "status": thread_status,
                    "completed_work": thread_status == "done",
                    "task": _truncate(t.get("goal") or t.get("title") or tid, 120),
                    "activity": None,
                    "model": None,
                    "unread": thread_unread,
                    "step_count": sum(int(m.get("step_count") or 0) for m in thread_members),
                    "session_id": None,
                }
            )
            node_ids.add(thread_node_id)

        parent_by_member: dict[str, str] = {}
        for m in non_coord_members:
            mname = str(m.get("name") or "")
            if not mname:
                continue
            added_by = m.get("added_by")
            if mname in assigned_to_thread:
                parent_by_member[mname] = assigned_to_thread[mname]
            elif isinstance(added_by, str) and added_by in member_by_name and added_by != mname:
                parent_by_member[mname] = added_by
            else:
                parent_by_member[mname] = root_id

        # Break any accidental cycle in added_by parent chains.
        for mname in list(parent_by_member.keys()):
            seen_chain: set[str] = {mname}
            cur = parent_by_member[mname]
            while cur in parent_by_member:
                if cur in seen_chain:
                    parent_by_member[mname] = root_id
                    break
                seen_chain.add(cur)
                cur = parent_by_member[cur]

        for m in non_coord_members:
            mname = str(m.get("name") or "")
            if not mname:
                continue
            raw_status = str(m.get("status") or "waiting")
            completed = bool(m.get("completed_work")) or raw_status == "done"
            if raw_status == "killed":
                node_status = "killed"
            elif raw_status == "working":
                node_status = "working"
            elif completed:
                node_status = "done"
            else:
                node_status = raw_status

            is_util = bool(m.get("is_utility")) or _is_utility_member(mname)
            raw_cid = str(m.get("conversation_id") or "")
            nodes.append(
                {
                    "id": mname,
                    "parent_id": parent_by_member.get(mname, root_id),
                    "name": mname,
                    "subtitle": str(m.get("role") or "worker"),
                    "kind": "utility" if is_util else "worker",
                    "status": node_status,
                    "completed_work": completed,
                    "task": _truncate(m.get("task") or m.get("latest_brief"), 120),
                    "activity": _truncate(m.get("activity"), 120),
                    "model": m.get("model"),
                    "unread": 0 if node_status == "killed" else int(m.get("unread") or 0),
                    "step_count": int(m.get("step_count") or 0),
                    "session_id": om_session_map.get(raw_cid),
                    "swarm_member": mname,
                    "has_transcript": bool(raw_cid),
                }
            )
            node_ids.add(mname)
    else:
        raw_root_id = str(root_info.get("id") or "root")
        root_id = f"root:{raw_root_id}"
        root_running = root_info.get("live_status") in ("running", "launching")
        all_subs_done = bool(subagents) and all(s.get("status") == "done" for s in subagents)
        root_status = "working" if root_running else ("done" if all_subs_done else "waiting")
        nodes.append(
            {
                "id": root_id,
                "parent_id": None,
                "name": _truncate(root_info.get("title"), 40) or "Root",
                "subtitle": root_info.get("title") or "Root Session",
                "kind": "coordinator",
                "status": root_status,
                "completed_work": root_status == "done",
                "task": None,
                "activity": None,
                "model": root_info.get("model"),
                "unread": 0,
                "step_count": 0,
                "session_id": root_info.get("id"),
            }
        )
        node_ids.add(root_id)

    if subagents:
        sub_id_set = {str(s.get("id") or "") for s in subagents if s.get("id")}
        ordered_subs = sorted(subagents, key=lambda item: int(item.get("depth") or 1))
        for s in ordered_subs:
            sid = str(s.get("id") or "")
            if not sid:
                continue
            raw_pid = s.get("parent_id")
            parent_id = f"sub:{raw_pid}" if isinstance(raw_pid, str) and raw_pid in sub_id_set else root_id
            sub_node_id = f"sub:{sid}"
            st = str(s.get("status") or "waiting")
            nodes.append(
                {
                    "id": sub_node_id,
                    "parent_id": parent_id,
                    "name": str(s.get("role") or "Subagent"),
                    "subtitle": s.get("agent_type"),
                    "kind": "subagent",
                    "status": st,
                    "completed_work": st == "done",
                    "task": _truncate(s.get("task_summary"), 120),
                    "activity": _truncate(s.get("latest_activity"), 120),
                    "model": s.get("model"),
                    "unread": 0,
                    "step_count": 0,
                    "session_id": sid,
                }
            )
            node_ids.add(sub_node_id)

    edges: list[dict[str, Any]] = [
        {"from": n["parent_id"], "to": n["id"], "kind": "hierarchy"}
        for n in nodes
        if n["parent_id"] is not None
    ]

    if native_swarm is not None:
        handoff_agg: dict[tuple[str, str], dict[str, Any]] = {}
        for post in native_swarm.get("board") or []:
            if not isinstance(post, dict):
                continue
            src = str(post.get("agent") or "")
            if src not in node_ids:
                continue
            label, _ = _classify_post_handoff(post)
            seen_targets: set[str] = set()
            for dst in _post_target_mentions(post):
                if not isinstance(dst, str) or dst == "all" or dst == src or dst in seen_targets:
                    continue
                if dst not in node_ids:
                    continue
                seen_targets.add(dst)
                key = (src, dst)
                if key not in handoff_agg:
                    handoff_agg[key] = {
                        "from": src,
                        "to": dst,
                        "kind": "handoff",
                        "label": label,
                        "count": 1,
                    }
                else:
                    handoff_agg[key]["count"] += 1
                    handoff_agg[key]["label"] = label
        edges.extend(handoff_agg.values())

    return {
        "root_id": root_id,
        "nodes": nodes,
        "edges": edges,
    }


def _make_workflow_owner(
    m: dict[str, Any],
    om_session_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    raw_status = str(m.get("status") or "waiting")
    if raw_status == "killed":
        st = "killed"
    elif raw_status == "working":
        st = "working"
    elif m.get("completed_work"):
        st = "done"
    else:
        st = raw_status
    raw_cid = str(m.get("conversation_id") or "")
    return {
        "name": str(m.get("name") or "worker"),
        "status": st,
        "activity": _truncate(m.get("activity"), 100),
        "session_id": (om_session_map or {}).get(raw_cid),
    }


def _summarize_tool_call_brief(name: str, args: dict[str, Any] | None) -> str:
    norm = _normalize_tool_name(name)
    detail = ""
    if isinstance(args, dict):
        for key in ("toolSummary", "Description", "Path", "CommandLine", "Prompt", "query", "Recipient"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                detail = val.strip()
                if key == "Path":
                    detail = os.path.basename(detail.rstrip("/")) or detail
                break
        if not detail and norm == "call_mcp_tool" and isinstance(args.get("ToolName"), str):
            detail = args["ToolName"].strip()
    if detail:
        return _truncate(f"{norm}: {detail}", 96) or norm
    return norm


def _load_session_timeline(
    conversation_store: Any,
    root: Any,
    brain_roots: list[Path],
    candidate_ids: list[str],
) -> list[dict[str, Any]]:
    """Load chronological normalized events from ConversationStore, falling back to transcript."""
    events: list[dict[str, Any]] = []
    if conversation_store is not None and getattr(root, "id", None):
        try:
            raw_items = list(
                reversed(
                    conversation_store.list_items(
                        root.id, limit=_SINGLE_TIMELINE_ITEM_LIMIT, order="desc"
                    ).data
                )
            )
        except Exception:
            raw_items = []

        if raw_items:
            output_by_call_id: dict[str, str] = {}
            for it in raw_items:
                itype, data = _item_type_and_data(it)
                if itype == "function_call_output":
                    cid = data.get("call_id")
                    if isinstance(cid, str) and cid:
                        st_raw = getattr(it, "status", None)
                        st_val = str(getattr(st_raw, "value", st_raw) or "completed").lower()
                        output_by_call_id[cid] = st_val

            for it in raw_items:
                itype, data = _item_type_and_data(it)
                if itype == "message":
                    role = str(data.get("role") or "").lower()
                    txt = _extract_message_text(data)
                    if role == "user" and txt:
                        events.append({"kind": "user", "text": txt})
                    elif role == "assistant" and txt:
                        events.append({"kind": "assistant", "text": txt})
                elif itype == "function_call":
                    name = str(data.get("name") or "tool")
                    args = _parse_fc_args(data.get("arguments"))
                    call_id = data.get("call_id")
                    st_raw = getattr(it, "status", None)
                    st_val = str(getattr(st_raw, "value", st_raw) or "").lower()
                    if isinstance(call_id, str) and call_id in output_by_call_id:
                        out_st = output_by_call_id[call_id]
                        call_status = "failed" if out_st in ("failed", "error") else "completed"
                    elif st_val in ("failed", "error"):
                        call_status = "failed"
                    elif st_val in ("in_progress", "running", "pending"):
                        call_status = "running"
                    else:
                        call_status = "completed"
                    events.append(
                        {
                            "kind": "tool_call",
                            "name": name,
                            "args": args,
                            "status": call_status,
                            "summary": _summarize_tool_call_brief(name, args),
                        }
                    )
                elif itype == "error":
                    msg = data.get("message") or data.get("title")
                    if isinstance(msg, str) and msg.strip():
                        events.append({"kind": "error", "text": _truncate(msg, 120) or msg.strip()})
            if events:
                return events

    for broot in brain_roots:
        for cid in candidate_ids:
            if not cid:
                continue
            logs_dir = broot / cid / ".system_generated" / "logs"
            for fname, max_bytes in (
                ("transcript_full.jsonl", _FULL_STEPS_TAIL_BYTES),
                ("transcript.jsonl", _STEPS_TAIL_BYTES),
            ):
                tpath = logs_dir / fname
                if not tpath.is_file():
                    continue
                records = _read_tail_jsonl(tpath, max_bytes=max_bytes)
                if not records:
                    continue
                for rec in records:
                    rtype = str(rec.get("type") or "")
                    rstatus = str(rec.get("status") or "").upper()
                    if rtype == "USER_INPUT":
                        txt = rec.get("content") or rec.get("text") or rec.get("user_input")
                        if isinstance(txt, str) and txt.strip():
                            events.append({"kind": "user", "text": _truncate(txt, 160)})
                    elif rtype == "PLANNER_RESPONSE":
                        calls = rec.get("tool_calls")
                        has_calls = isinstance(calls, list) and len(calls) > 0
                        if isinstance(calls, list):
                            for tc in calls:
                                if not isinstance(tc, dict):
                                    continue
                                nm = str(tc.get("name") or "tool")
                                args = _parse_fc_args(tc.get("args"))
                                events.append(
                                    {
                                        "kind": "tool_call",
                                        "name": nm,
                                        "args": args,
                                        "status": "running" if rstatus == "RUNNING" else "completed",
                                        "summary": _summarize_tool_call_brief(nm, args),
                                    }
                                )
                        content = rec.get("content") or rec.get("response")
                        if isinstance(content, str) and content.strip() and not has_calls:
                            events.append({"kind": "assistant", "text": _truncate(content, 160)})
                if events:
                    return events
    return events


def _classify_tool_phase(name: str, args: dict[str, Any] | None) -> str:
    norm = _normalize_tool_name(name).lower()
    if norm in _WAIT_TOOL_NAMES:
        return "wait"
    if norm in _EDIT_TOOL_NAMES:
        return "edit"
    if norm in _INSPECT_TOOL_NAMES:
        return "inspect"
    if norm == "call_mcp_tool" and isinstance(args, dict):
        sub_tool = str(args.get("ToolName") or "").lower()
        if sub_tool in _INSPECT_TOOL_NAMES:
            return "inspect"
        if sub_tool in _EDIT_TOOL_NAMES:
            return "edit"
    if norm == "run_command" and isinstance(args, dict):
        cmd_blob = " ".join(
            str(args.get(k) or "") for k in ("CommandLine", "toolSummary") if args.get(k)
        )
        if _VERIFY_CMD_RE.search(cmd_blob):
            return "verify"
        cmd_low = cmd_blob.lower()
        if any(tok in cmd_low for tok in ("git status", "git log", "ls ", "find ", "cat ", "head ", "tail ", "grep ", "rg ")):
            return "inspect"
    return "action"


def _phase_title(phase: str) -> str:
    if phase == "inspect":
        return _tr("调研与检查", "Inspect & Research")
    if phase == "edit":
        return _tr("修改与实现", "Edit & Implement")
    if phase == "verify":
        return _tr("测试与验证", "Test & Verify")
    if phase == "wait":
        return _tr("等待后台任务", "Wait for Background Task")
    return _tr("执行命令与操作", "Execute Actions")


def _extract_journal_plan_steps(
    events: list[dict[str, Any]],
    *,
    root_running: bool,
    latest_tool_activity: str | None,
    agent_name: str,
) -> tuple[int, list[dict[str, Any]]] | None:
    plan_idx = -1
    plan_args: dict[str, Any] | None = None
    for idx, ev in enumerate(events):
        if ev.get("kind") != "tool_call":
            continue
        if _normalize_tool_name(str(ev.get("name") or "")).lower() == "sys_journal_write_plan":
            args = ev.get("args")
            if isinstance(args, dict) and isinstance(args.get("steps"), list) and args["steps"]:
                plan_idx = idx
                plan_args = args
    if plan_idx < 0 or plan_args is None:
        return None

    step_status_by_id: dict[str, str] = {}
    step_detail_by_id: dict[str, str] = {}
    latest_update_idx = plan_idx
    for idx in range(plan_idx + 1, len(events)):
        ev = events[idx]
        if ev.get("kind") != "tool_call":
            continue
        if _normalize_tool_name(str(ev.get("name") or "")).lower() == "sys_journal_write_status":
            args = ev.get("args")
            if not isinstance(args, dict):
                continue
            sid = str(args.get("step") or "").strip()
            if not sid:
                continue
            latest_update_idx = idx
            raw_st = str(args.get("status") or "").strip().lower()
            if raw_st in ("started", "in_progress", "running"):
                step_status_by_id[sid] = "in_progress"
            elif raw_st in ("done", "completed", "complete"):
                step_status_by_id[sid] = "done"
            elif raw_st in ("failed", "error"):
                step_status_by_id[sid] = "failed"
            elif raw_st in ("blocked", "waiting"):
                step_status_by_id[sid] = raw_st
            elif raw_st in ("skipped", "skip"):
                step_status_by_id[sid] = "skipped"
            txt = args.get("text")
            if isinstance(txt, str) and txt.strip():
                step_detail_by_id[sid] = _truncate(txt, 110) or txt.strip()

    steps_out: list[dict[str, Any]] = []
    for idx, raw_step in enumerate(plan_args["steps"], start=1):
        if not isinstance(raw_step, dict):
            continue
        sid = str(raw_step.get("id") or f"step-{idx}").strip()
        title = str(raw_step.get("name") or raw_step.get("title") or sid).strip()
        if not title:
            continue
        detail = step_detail_by_id.get(sid)
        if not detail and isinstance(raw_step.get("goal"), str):
            first_line = next(
                (ln.strip() for ln in raw_step["goal"].splitlines() if ln.strip()),
                "",
            )
            detail = _truncate(_clean_markdown_title(first_line), 110) if first_line else None
        st = step_status_by_id.get(sid, "pending")
        owners: list[dict[str, Any]] = []
        if st == "in_progress" and root_running and latest_tool_activity:
            owners.append(
                {
                    "name": agent_name,
                    "status": "working",
                    "activity": latest_tool_activity,
                    "session_id": None,
                }
            )
        steps_out.append(
            {
                "title": title,
                "detail": detail,
                "status": st,
                "parallel": False,
                "owners": owners,
            }
        )
    if not steps_out:
        return None
    return latest_update_idx, steps_out


def _extract_single_agent_workflow_spec(
    timeline: list[dict[str, Any]],
    root: Any,
) -> tuple[str, list[dict[str, Any]]] | None:
    """Derive a structured workflow (steps, journal_plan, plan, or execution_trace) for a single session."""
    if not timeline:
        return None

    last_user_idx = -1
    for idx, ev in enumerate(timeline):
        if ev.get("kind") == "user":
            last_user_idx = idx
    turn_events = timeline[last_user_idx:] if last_user_idx >= 0 else list(timeline)
    if not turn_events:
        return None

    labels = getattr(root, "labels", None) or {}
    live_status = getattr(root, "live_status", None)
    root_running = live_status in ("running", "launching") or bool(getattr(root, "background_work_running", False))
    root_blocked = (
        live_status == "waiting"
        or bool(getattr(root, "blocked_on", None))
        or (getattr(root, "pending_elicitation_count", 0) or 0) > 0
    )
    root_failed = live_status == "failed" or bool(labels.get("omnigent.latest_activity_error"))
    agent_name = (
        getattr(root, "reported_model", None)
        or getattr(root, "model_override", None)
        or _tr("主代理", "Main Agent")
    )

    turn_tool_calls = [ev for ev in turn_events if ev.get("kind") == "tool_call"]
    search_events = turn_events
    if not turn_tool_calls:
        all_tools = [ev for ev in timeline if ev.get("kind") == "tool_call"]
        if any(
            _normalize_tool_name(str(ev.get("name") or "")).lower()
            in ("update_steps", "todowrite", "update_plan", "sys_journal_write_plan", "exit_plan_mode")
            for ev in all_tools
        ):
            search_events = timeline

    latest_tool_activity: str | None = None
    for ev in reversed(search_events):
        if ev.get("kind") == "tool_call":
            latest_tool_activity = ev.get("summary")
            break

    # 1. Explicit checklist (update_steps / TodoWrite / update_plan) vs 2. Session journal plan
    checklist_idx = -1
    checklist_items: list[dict[str, str]] | None = None
    for idx, ev in enumerate(search_events):
        if ev.get("kind") != "tool_call":
            continue
        parsed = _extract_checklist_from_call(str(ev.get("name") or ""), ev.get("args"))
        if parsed:
            checklist_idx = idx
            checklist_items = parsed

    journal_res = _extract_journal_plan_steps(
        search_events,
        root_running=root_running,
        latest_tool_activity=latest_tool_activity,
        agent_name=agent_name,
    )

    if checklist_items is not None and (journal_res is None or checklist_idx >= journal_res[0]):
        steps_out: list[dict[str, Any]] = []
        for s in checklist_items:
            st = _normalize_step_status(s.get("status"))
            owners: list[dict[str, Any]] = []
            if st == "in_progress" and root_running and latest_tool_activity:
                owners.append(
                    {
                        "name": agent_name,
                        "status": "working",
                        "activity": latest_tool_activity,
                        "session_id": None,
                    }
                )
            steps_out.append(
                {
                    "title": s["title"],
                    "detail": None,
                    "status": st,
                    "parallel": False,
                    "owners": owners,
                }
            )
        return "steps", steps_out

    if journal_res is not None:
        return "journal_plan", journal_res[1]

    # 3. Markdown plan from exit_plan_mode
    plan_idx = -1
    plan_text = ""
    for idx, ev in enumerate(search_events):
        if ev.get("kind") != "tool_call":
            continue
        if _normalize_tool_name(str(ev.get("name") or "")).lower() == "exit_plan_mode":
            args = ev.get("args")
            if isinstance(args, dict) and isinstance(args.get("plan"), str) and args["plan"].strip():
                plan_idx = idx
                plan_text = args["plan"]

    if plan_idx >= 0:
        plan_steps = parse_plan_markdown_steps(plan_text)
        if plan_steps:
            post_events = search_events[plan_idx + 1 :]
            last_post_tool = -1
            last_post_assistant = -1
            for pidx, ev in enumerate(post_events):
                if ev.get("kind") == "tool_call":
                    last_post_tool = pidx
                elif ev.get("kind") == "assistant":
                    last_post_assistant = pidx
            has_final_reply = last_post_assistant > last_post_tool and last_post_assistant >= 0
            any_checked = any(s.get("status") == "done" for s in plan_steps)

            plan_out: list[dict[str, Any]] = []
            for idx, s in enumerate(plan_steps):
                if has_final_reply and not root_running and not root_failed and not root_blocked:
                    st = "done"
                elif root_failed:
                    st = "failed" if idx == 0 else "pending"
                elif root_blocked:
                    st = "blocked" if idx == 0 else "pending"
                elif any_checked:
                    st = s.get("status") or "pending"
                else:
                    st = "in_progress" if idx == 0 else "pending"

                owners = []
                if st == "in_progress" and root_running and latest_tool_activity:
                    owners.append(
                        {
                            "name": agent_name,
                            "status": "working",
                            "activity": latest_tool_activity,
                            "session_id": None,
                        }
                    )
                plan_out.append(
                    {
                        "title": s["title"],
                        "detail": s.get("detail"),
                        "status": st,
                        "parallel": False,
                        "owners": owners,
                    }
                )
            return "plan", plan_out

    # 4. Synthesize semantic execution phases from tool trace
    user_text = next((ev.get("text") for ev in turn_events if ev.get("kind") == "user"), None)
    last_tool_idx = -1
    last_assistant_idx = -1
    last_assistant_text: str | None = None
    last_error_text: str | None = None

    for idx, ev in enumerate(turn_events):
        k = ev.get("kind")
        if k == "tool_call":
            last_tool_idx = idx
        elif k == "assistant":
            last_assistant_idx = idx
            last_assistant_text = ev.get("text")
        elif k == "error":
            last_error_text = ev.get("text")

    has_final_reply = last_assistant_idx > last_tool_idx and last_assistant_idx >= 0
    tool_events = [
        ev
        for ev in turn_events
        if ev.get("kind") == "tool_call"
        and _normalize_tool_name(str(ev.get("name") or "")).lower() not in _PLANNING_META_TOOLS
    ]

    groups: list[dict[str, Any]] = []
    for ev in tool_events:
        phase = _classify_tool_phase(str(ev.get("name") or ""), ev.get("args"))
        summary = ev.get("summary") or _normalize_tool_name(str(ev.get("name") or "tool"))
        status = ev.get("status") or "completed"
        if groups and groups[-1]["phase"] == phase:
            groups[-1]["calls"].append(summary)
            groups[-1]["statuses"].append(status)
        else:
            groups.append({"phase": phase, "calls": [summary], "statuses": [status]})

    while len(groups) > 8:
        best_idx = 1
        best_len = len(groups[1]["calls"]) + len(groups[2]["calls"])
        for i in range(1, len(groups) - 2):
            comb = len(groups[i]["calls"]) + len(groups[i + 1]["calls"])
            if comb < best_len:
                best_idx = i
                best_len = comb
        merged_calls = groups[best_idx]["calls"] + groups[best_idx + 1]["calls"]
        merged_statuses = groups[best_idx]["statuses"] + groups[best_idx + 1]["statuses"]
        groups[best_idx : best_idx + 2] = [
            {
                "phase": groups[best_idx]["phase"],
                "calls": merged_calls,
                "statuses": merged_statuses,
            }
        ]

    trace_steps: list[dict[str, Any]] = []
    req_done = bool(tool_events) or has_final_reply or bool(last_error_text) or not root_running
    trace_steps.append(
        {
            "title": _tr("理解任务", "Understand Request"),
            "detail": _truncate(user_text, 110),
            "status": "done" if req_done else "in_progress",
            "parallel": False,
            "owners": [],
        }
    )

    last_phase_active = False
    for g_idx, grp in enumerate(groups):
        is_last_grp = g_idx == len(groups) - 1
        distinct: list[str] = []
        for c in grp["calls"]:
            if c not in distinct:
                distinct.append(c)
        detail = " · ".join(distinct[:3])
        if len(grp["calls"]) > 1:
            cnt_note = _tr(f"共 {len(grp['calls'])} 次调用", f"{len(grp['calls'])} calls")
            detail = f"{detail} ({cnt_note})" if detail else cnt_note
        detail = _truncate(detail, 120)

        owners: list[dict[str, Any]] = []
        if not is_last_grp:
            st = "done"
        else:
            has_running = "running" in grp["statuses"]
            has_failed = "failed" in grp["statuses"]
            if has_failed and root_failed:
                st = "failed"
            elif has_running or (root_running and not has_final_reply and grp["phase"] != "wait"):
                st = "in_progress"
                last_phase_active = True
                owners.append(
                    {
                        "name": agent_name,
                        "status": "working",
                        "activity": grp["calls"][-1],
                        "session_id": None,
                    }
                )
            elif grp["phase"] == "wait" and root_running and not has_final_reply:
                st = "waiting"
                last_phase_active = True
                owners.append(
                    {
                        "name": agent_name,
                        "status": "waiting",
                        "activity": grp["calls"][-1],
                        "session_id": None,
                    }
                )
            else:
                st = "done"

        trace_steps.append(
            {
                "title": _phase_title(grp["phase"]),
                "detail": detail,
                "status": st,
                "parallel": False,
                "owners": owners,
            }
        )

    if has_final_reply and not root_running:
        final_st = "done"
        final_detail = _truncate(last_assistant_text, 110)
    elif root_failed:
        final_st = "failed"
        final_detail = _truncate(last_error_text, 110) or _tr("执行异常中断", "Execution failed")
    elif root_blocked:
        final_st = "blocked"
        final_detail = _tr("等待用户确认或输入", "Waiting for user confirmation or input")
    elif root_running:
        if last_phase_active:
            final_st = "pending"
            final_detail = _tr("等待当前步骤完成后输出", "Waiting for current step to finish")
        else:
            final_st = "in_progress"
            final_detail = _tr("正在思考并生成回复…", "Thinking and composing reply…")
    else:
        final_st = "pending"
        final_detail = None

    trace_steps.append(
        {
            "title": _tr("整理并回复", "Synthesize & Reply"),
            "detail": final_detail,
            "status": final_st,
            "parallel": False,
            "owners": (
                [
                    {
                        "name": agent_name,
                        "status": "working",
                        "activity": final_detail,
                        "session_id": None,
                    }
                ]
                if final_st == "in_progress"
                else []
            ),
        }
    )

    return "execution_trace", trace_steps


def build_workflow(
    native_swarm: dict[str, Any] | None,
    subagent_tree: dict[str, Any] | None,
    *,
    explicit_steps: list[dict[str, str]] | None = None,
    single_source: str | None = None,
    single_steps: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Build the ordered Workflow Flowchart steps, summary, and recent handoffs."""
    subagents = list((subagent_tree or {}).get("subagents") or [])
    if native_swarm is None and not subagents and not explicit_steps and not single_steps:
        return None

    root_info = dict((subagent_tree or {}).get("root") or {})
    om_session_map = _build_om_session_map(subagent_tree)
    steps_raw: list[dict[str, Any]] = []
    source: str

    if single_steps:
        source = single_source or "execution_trace"
        for s in single_steps:
            steps_raw.append(
                {
                    "title": str(s.get("title") or ""),
                    "detail": _truncate(s.get("detail"), 120) if isinstance(s.get("detail"), str) else None,
                    "status": _normalize_step_status(s.get("status")),
                    "parallel": bool(s.get("parallel")),
                    "owners": list(s.get("owners") or []),
                }
            )
    elif explicit_steps:
        source = "steps"
        working_owners: list[dict[str, Any]] = []
        if native_swarm is not None:
            for m in native_swarm.get("members") or []:
                if m.get("role") == "coordinator" or m.get("name") == "coordinator":
                    continue
                if m.get("status") == "working":
                    working_owners.append(_make_workflow_owner(m, om_session_map))
        for s in subagents:
            if s.get("status") == "working":
                working_owners.append(
                    {
                        "name": str(s.get("role") or "Subagent"),
                        "status": "working",
                        "activity": _truncate(s.get("latest_activity") or s.get("task_summary"), 100),
                        "session_id": s.get("id"),
                    }
                )

        for s in explicit_steps:
            st = _normalize_step_status(s.get("status"))
            owners = list(working_owners) if (st == "in_progress" and working_owners) else []
            steps_raw.append(
                {
                    "title": str(s.get("title") or ""),
                    "detail": _truncate(s.get("detail"), 120) if isinstance(s.get("detail"), str) else None,
                    "status": st,
                    "parallel": len(owners) > 1,
                    "owners": owners,
                }
            )
    elif native_swarm is not None:
        source = "swarm_threads"
        members = list(native_swarm.get("members") or [])
        coord_member = next(
            (m for m in members if m.get("role") == "coordinator" or m.get("name") == "coordinator"),
            None,
        )
        non_coord = [
            m
            for m in members
            if not (m.get("role") == "coordinator" or m.get("name") == "coordinator")
        ]
        member_by_name = {str(m.get("name") or ""): m for m in non_coord if m.get("name")}
        mentioned_names = _board_mentioned_names(native_swarm)
        has_brief = any(
            isinstance(p, dict) and p.get("kind") == "brief"
            for p in (native_swarm.get("board") or [])
        )
        coord_sid = root_info.get("id") or om_session_map.get(
            str((coord_member or {}).get("conversation_id") or native_swarm.get("coordinator_conv_id") or "")
        )
        goal = native_swarm.get("goal") if isinstance(native_swarm.get("goal"), dict) else {}
        plan_done = len(non_coord) > 0 or has_brief
        steps_raw.append(
            {
                "title": _tr("规划与任务派发", "Plan & Dispatch"),
                "detail": _truncate(goal.get("line") or goal.get("title"), 120),
                "status": "done" if plan_done else "in_progress",
                "parallel": False,
                "owners": [
                    {
                        "name": "coordinator",
                        "status": "done" if plan_done else "working",
                        "activity": _truncate((coord_member or {}).get("activity"), 100),
                        "session_id": coord_sid,
                    }
                ],
            }
        )

        middle_steps: list[dict[str, Any]] = []
        threads = [t for t in (native_swarm.get("threads") or []) if isinstance(t, dict)]
        if threads:
            thread_entries: list[tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]] = []
            for t in threads:
                t_members = [
                    member_by_name[n]
                    for n in (t.get("tasks") or [])
                    if isinstance(n, str) and n in member_by_name
                ]
                non_util = [
                    m
                    for m in t_members
                    if not (m.get("is_utility") or _is_utility_member(str(m.get("name") or "")))
                ]
                thread_entries.append((t, t_members, non_util))

            has_non_util_thread = any(
                not (len(t_m) > 0 and len(nu) == 0) for _, t_m, nu in thread_entries
            )
            for idx, (t, t_members, non_util) in enumerate(thread_entries, start=1):
                if has_non_util_thread and len(t_members) > 0 and len(non_util) == 0:
                    continue
                owners_src = non_util if non_util else t_members
                st = _swarm_group_status(t_members, mentioned_names)
                middle_steps.append(
                    {
                        "title": str(t.get("title") or t.get("id") or f"Thread {idx}"),
                        "detail": _truncate(t.get("goal"), 120),
                        "status": st,
                        "parallel": len(owners_src) > 1,
                        "owners": [_make_workflow_owner(m, om_session_map) for m in owners_src],
                    }
                )
        else:
            non_util_all = [
                m
                for m in non_coord
                if not (m.get("is_utility") or _is_utility_member(str(m.get("name") or "")))
            ]
            verify_workers = [
                m
                for m in non_util_all
                if _VERIFY_ROLE_RE.search(str(m.get("name") or ""))
                or _VERIFY_ROLE_RE.search(str(m.get("role") or ""))
            ]
            verify_names = {str(m.get("name") or "") for m in verify_workers}
            exec_workers = [m for m in non_util_all if str(m.get("name") or "") not in verify_names]

            if exec_workers or not verify_workers:
                middle_steps.append(
                    {
                        "title": _tr("并行执行与实现", "Parallel Execution"),
                        "detail": _tr("Swarm 成员并行实现任务", "Parallel implementation by swarm workers"),
                        "status": _swarm_group_status(exec_workers, mentioned_names),
                        "parallel": len(exec_workers) > 1,
                        "owners": [_make_workflow_owner(m, om_session_map) for m in exec_workers],
                    }
                )
            if verify_workers:
                middle_steps.append(
                    {
                        "title": _tr("测试与验收", "Verification"),
                        "detail": _tr("独立核验与测试检查", "Independent verification and testing"),
                        "status": _swarm_group_status(verify_workers, mentioned_names),
                        "parallel": len(verify_workers) > 1,
                        "owners": [_make_workflow_owner(m, om_session_map) for m in verify_workers],
                    }
                )

        steps_raw.extend(middle_steps)

        coord_done = bool(native_swarm.get("coordinator_done"))
        all_mid_done = bool(middle_steps) and all(s["status"] == "done" for s in middle_steps)
        coord_working = (coord_member or {}).get("status") == "working"
        if coord_done:
            final_status = "done"
        elif all_mid_done and coord_working:
            final_status = "in_progress"
        else:
            final_status = "pending"
        steps_raw.append(
            {
                "title": _tr("汇总验收与交付", "Integration & Delivery"),
                "detail": _tr("汇总结果并向用户交付", "Synthesize results and deliver"),
                "status": final_status,
                "parallel": False,
                "owners": [
                    {
                        "name": "coordinator",
                        "status": "done"
                        if final_status == "done"
                        else str((coord_member or {}).get("status") or "waiting"),
                        "activity": _truncate((coord_member or {}).get("activity"), 100),
                        "session_id": coord_sid,
                    }
                ],
            }
        )
    else:
        source = "subagent_waves"
        root_title = _truncate(root_info.get("title"), 120)
        steps_raw.append(
            {
                "title": _tr("主代理启动与派发", "Root Dispatch"),
                "detail": root_title,
                "status": "done",
                "parallel": False,
                "owners": [
                    {
                        "name": "root",
                        "status": "done",
                        "activity": None,
                        "session_id": root_info.get("id"),
                    }
                ],
            }
        )

        by_depth: dict[int, list[dict[str, Any]]] = {}
        for s in subagents:
            d = int(s.get("depth") or 1)
            by_depth.setdefault(d, []).append(s)

        for depth in sorted(by_depth.keys()):
            wave = by_depth[depth]
            statuses = [str(s.get("status") or "waiting") for s in wave]
            if "working" in statuses:
                w_status = "in_progress"
            elif "blocked" in statuses:
                w_status = "blocked"
            elif "failed" in statuses:
                w_status = "failed"
            elif all(st == "done" for st in statuses):
                w_status = "done"
            else:
                w_status = "waiting"
            steps_raw.append(
                {
                    "title": _tr(f"第 {depth} 层子代理协作", f"Wave {depth} Subagents"),
                    "detail": _truncate(
                        ", ".join(str(s.get("role") or "Subagent") for s in wave[:4]), 120
                    ),
                    "status": w_status,
                    "parallel": len(wave) > 1,
                    "owners": [
                        {
                            "name": str(s.get("role") or "Subagent"),
                            "status": str(s.get("status") or "waiting"),
                            "activity": _truncate(
                                s.get("latest_activity") or s.get("task_summary"), 100
                            ),
                            "session_id": s.get("id"),
                        }
                        for s in wave
                    ],
                }
            )

        root_running = root_info.get("live_status") in ("running", "launching")
        all_subs_done = all(s.get("status") == "done" for s in subagents)
        if all_subs_done and not root_running:
            final_status = "done"
        elif all_subs_done and root_running:
            final_status = "in_progress"
        else:
            final_status = "pending"
        steps_raw.append(
            {
                "title": _tr("主代理汇总交付", "Root Synthesis & Delivery"),
                "detail": root_title,
                "status": final_status,
                "parallel": False,
                "owners": [
                    {
                        "name": "root",
                        "status": "done"
                        if final_status == "done"
                        else ("working" if root_running else "waiting"),
                        "activity": None,
                        "session_id": root_info.get("id"),
                    }
                ],
            }
        )

    steps: list[dict[str, Any]] = []
    counts = {
        "done": 0,
        "skipped": 0,
        "in_progress": 0,
        "waiting": 0,
        "blocked": 0,
        "pending": 0,
        "failed": 0,
    }
    for idx, raw_step in enumerate(steps_raw, start=1):
        st = raw_step["status"]
        if st in counts:
            counts[st] += 1
        steps.append(
            {
                "id": f"step-{idx}",
                "index": idx,
                "title": raw_step["title"],
                "detail": raw_step.get("detail"),
                "status": st,
                "parallel": bool(raw_step.get("parallel")),
                "owners": list(raw_step.get("owners") or []),
            }
        )

    total = len(steps)
    done_effective = counts["done"] + counts["skipped"]
    percent = round(done_effective * 100 / total) if total > 0 else 0
    current_step = (
        next((s for s in steps if s["status"] == "in_progress"), None)
        or next((s for s in steps if s["status"] in ("blocked", "waiting", "failed")), None)
        or next((s for s in steps if s["status"] == "pending"), None)
        or (steps[-1] if steps else None)
    )

    handoffs: list[dict[str, Any]] = []
    if native_swarm is not None:
        for post in native_swarm.get("board") or []:
            if not isinstance(post, dict):
                continue
            src = str(post.get("agent") or "unknown")
            _, h_kind = _classify_post_handoff(post)
            snippet = _truncate(post.get("text"), 100) or ""
            seen_targets: set[str] = set()
            for dst in _post_target_mentions(post):
                if not isinstance(dst, str) or dst == "all" or dst == src or dst in seen_targets:
                    continue
                seen_targets.add(dst)
                handoffs.append(
                    {
                        "seq": post.get("seq"),
                        "from": src,
                        "to": dst,
                        "kind": h_kind,
                        "snippet": snippet,
                        "time": post.get("time"),
                    }
                )

    return {
        "source": source,
        "summary": {
            "total": total,
            "done": counts["done"],
            "skipped": counts["skipped"],
            "in_progress": counts["in_progress"],
            "waiting": counts["waiting"],
            "blocked": counts["blocked"],
            "pending": counts["pending"],
            "failed": counts["failed"],
            "percent": percent,
            "current_step_index": current_step["index"] if current_step else None,
            "current_step_title": current_step["title"] if current_step else None,
        },
        "steps": steps,
        "handoffs": handoffs[-20:],
    }


_TRANSCRIPT_CID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_TRANSCRIPT_FETCH_BYTES = 262144


def _resolve_root_conversation(conversation_store: Any, conv: Any) -> Any:
    root = conv
    root_id = getattr(conv, "root_conversation_id", None)
    if root_id and root_id != conv.id:
        maybe_root = conversation_store.get_conversation(root_id)
        if maybe_root is not None:
            root = maybe_root
    return root


def _find_native_swarm_with_roots(
    conversation_store: Any,
    conv: Any,
    *,
    brain_roots: list[Path] | None = None,
) -> tuple[Any, dict[str, Any] | None, list[Path]]:
    root = _resolve_root_conversation(conversation_store, conv)
    root_brains = list(brain_roots) if brain_roots is not None else _candidate_brain_roots(root)
    native_swarm = _find_native_swarm_for_conversation(root, brain_roots=root_brains)
    search_roots = list(root_brains)
    if native_swarm is None and conv.id != root.id and brain_roots is None:
        conv_brains = _candidate_brain_roots(conv)
        native_swarm = _find_native_swarm_for_conversation(conv, brain_roots=conv_brains)
        for p in conv_brains:
            if p not in search_roots:
                search_roots.append(p)
    return root, native_swarm, search_roots


def load_swarm_member_transcript(
    conversation_store: Any,
    conv: Any,
    session_id: str,
    member_name: str,
    *,
    limit: int = 40,
    brain_roots: list[Path] | None = None,
) -> dict[str, Any] | None:
    """Load read-only transcript steps for a native AGY /swarm member."""
    _, native_swarm, search_roots = _find_native_swarm_with_roots(
        conversation_store, conv, brain_roots=brain_roots
    )
    if native_swarm is None:
        return None
    members = native_swarm.get("members") or []
    member = next((m for m in members if str(m.get("name") or "") == member_name), None)
    if member is None:
        return None
    member_cid = str(member.get("conversation_id") or "")
    if not member_cid or not _TRANSCRIPT_CID_RE.fullmatch(member_cid):
        return None

    transcript_path: Path | None = None
    for broot in search_roots:
        try:
            broot_resolved = broot.resolve()
            cand = (broot_resolved / member_cid / ".system_generated" / "logs" / "transcript.jsonl").resolve()
            if cand.is_relative_to(broot_resolved) and cand.is_file():
                transcript_path = cand
                break
        except OSError:
            continue
    if transcript_path is None:
        return None

    capped_limit = max(1, min(int(limit), 100))
    records = _read_tail_jsonl(transcript_path, max_bytes=_TRANSCRIPT_FETCH_BYTES)
    entries: list[dict[str, Any]] = []
    for obj in records:
        tools: list[str] = []
        raw_tools = obj.get("tool_calls")
        if isinstance(raw_tools, list):
            for tc in raw_tools:
                if isinstance(tc, dict):
                    tools.append(_format_tool_call_activity(tc))

        text: str | None = None
        for key in ("content", "response", "text", "prompt", "user_input"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                text = _truncate(val.strip(), 480)
                break
        if not tools and not text:
            continue

        entries.append(
            {
                "step_index": obj.get("step_index"),
                "type": str(obj.get("type") or "STEP"),
                "status": obj.get("status"),
                "model": obj.get("model"),
                "created_at": obj.get("created_at"),
                "tools": tools,
                "text": text,
            }
        )

    return {
        "ok": True,
        "session_id": session_id,
        "member": {
            "name": member_name,
            "role": member.get("role"),
            "status": member.get("status"),
            "model": member.get("model"),
            "task": member.get("task"),
            "step_count": member.get("step_count"),
        },
        "total_lines": len(records),
        "entries": entries[-capped_limit:],
    }


def load_session_swarm_payload(
    conversation_store: Any,
    conv: Any,
    session_id: str,
) -> dict[str, Any]:
    """Assemble the full session-scoped Native Swarm + Subagent tree response payload."""
    root, native_swarm, step_roots = _find_native_swarm_with_roots(conversation_store, conv)

    subagent_tree = build_subagent_tree(conversation_store, root)
    sub_counts = subagent_tree["counts"]
    sub_active = (
        int(sub_counts.get("working", 0))
        + int(sub_counts.get("blocked", 0))
        + int(sub_counts.get("waiting", 0))
    )
    sub_total = int(sub_counts.get("total", 0))

    swarm_counts = native_swarm["counts"] if native_swarm is not None else {}
    swarm_active = int(swarm_counts.get("working", 0))
    swarm_total = int(swarm_counts.get("total", 0))

    if native_swarm is not None and sub_total > 0:
        mode = "both"
    elif native_swarm is not None:
        mode = "swarm"
    elif sub_total > 0:
        mode = "subagents"
    else:
        mode = "none"

    labels = getattr(root, "labels", None) or {}
    step_cids: list[str] = []
    for cand in (
        native_swarm.get("coordinator_conv_id") if native_swarm else None,
        getattr(root, "external_session_id", None),
        labels.get("omnigent.antigravity_native.subagent_cascade_id"),
        getattr(root, "id", None),
    ):
        if isinstance(cand, str) and cand and cand not in step_cids:
            step_cids.append(cand)

    org_chart: dict[str, Any] | None = None
    workflow: dict[str, Any] | None = None
    if mode != "none":
        explicit_steps = extract_latest_update_steps(
            step_roots,
            step_cids,
            conversation_store=conversation_store,
            root_conv_id=getattr(root, "id", None),
        )
        org_chart = build_org_chart(native_swarm, subagent_tree)
        workflow = build_workflow(native_swarm, subagent_tree, explicit_steps=explicit_steps)
    else:
        timeline = _load_session_timeline(conversation_store, root, step_roots, step_cids)
        single_spec = _extract_single_agent_workflow_spec(timeline, root)
        if single_spec is not None:
            single_source, single_steps = single_spec
            mode = "single"
            workflow = build_workflow(
                None,
                subagent_tree,
                single_source=single_source,
                single_steps=single_steps,
            )

    return {
        "ok": True,
        "scope": "session",
        "session_id": session_id,
        "root_session_id": root.id,
        "fetched_at": _utc_now_iso(),
        "mode": mode,
        "has_data": mode != "none",
        "active_count": sub_active + swarm_active,
        "total_count": sub_total + swarm_total,
        "native_swarm": native_swarm,
        "subagent_tree": subagent_tree,
        "org_chart": org_chart,
        "workflow": workflow,
    }
