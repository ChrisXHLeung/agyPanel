"""Read-only Swarm & Subagent division-of-labor data services."""

from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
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

_MAX_TREE_DEPTH = 4
_MAX_TREE_CHILDREN = 100
_TRANSCRIPT_TAIL_BYTES = 65536
_BOARD_TAIL_LIMIT = 60
_MENTION_RE = re.compile(r"(?<![A-Za-z0-9_-])@([A-Za-z0-9_-]+)")
_UUID_TAIL_RE = re.compile(
    r"^(?P<role>.+?):(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,}|[A-Za-z0-9_-]{12,})$",
    re.IGNORECASE,
)
_BRIDGE_ID_LABEL_KEY = "omnigent.antigravity_native.bridge_id"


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
                all_posts.append(
                    {
                        "seq": seq,
                        "agent": str(post.get("agent") or "unknown"),
                        "text": text,
                        "time": post.get("time"),
                        "mentions": _MENTION_RE.findall(text),
                    }
                )
        except OSError:
            pass

    tasks_map = plan_data.get("tasks") if isinstance(plan_data.get("tasks"), dict) else {}
    raw_members = members_data.get("members") if isinstance(members_data.get("members"), dict) else {}

    parsed_members: list[dict[str, Any]] = []
    counts = {"working": 0, "waiting": 0, "killed": 0, "total": 0}

    for name, info in raw_members.items():
        if not isinstance(info, dict):
            continue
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
            max(0, board_head_seq - last_read_seq)
            if isinstance(last_read_seq, int)
            else 0
        )

        parsed_members.append(
            {
                "name": str(name),
                "role": str(info.get("role") or "worker"),
                "conversation_id": member_conv_id,
                "model": info.get("model") or t_state.get("model"),
                "status": status,
                "wake_mode": wake_mode,
                "task": tasks_map.get(name) if isinstance(tasks_map.get(name), str) else None,
                "activity": t_state.get("activity"),
                "step_count": t_state.get("step_count", 0),
                "updated_at": t_state.get("updated_at"),
                "unread": unread,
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

    root_model, root_cost, _ = _subagent_model_and_usage(root)
    return {
        "root": {
            "id": root.id,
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


def load_session_swarm_payload(
    conversation_store: Any,
    conv: Any,
    session_id: str,
) -> dict[str, Any]:
    """Assemble the full session-scoped Native Swarm + Subagent tree response payload."""
    root = conv
    root_id = getattr(conv, "root_conversation_id", None)
    if root_id and root_id != conv.id:
        maybe_root = conversation_store.get_conversation(root_id)
        if maybe_root is not None:
            root = maybe_root

    brain_roots = _candidate_brain_roots(root)
    native_swarm = _find_native_swarm_for_conversation(root, brain_roots=brain_roots)
    if native_swarm is None and conv.id != root.id:
        native_swarm = _find_native_swarm_for_conversation(
            conv, brain_roots=_candidate_brain_roots(conv)
        )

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
    }
