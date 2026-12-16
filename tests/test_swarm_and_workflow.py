from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from dataclasses import dataclass, field
from pathlib import Path
from unittest import mock

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PACKAGE_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from agypanel import routes, swarm_service as service  # noqa: E402


@dataclass
class _FakeConv:
    id: str
    title: str | None = None
    root_conversation_id: str | None = None
    parent_conversation_id: str | None = None
    external_session_id: str | None = None
    labels: dict[str, str] = field(default_factory=dict)
    live_status: str | None = None
    background_work_running: bool = False
    blocked_on: str | None = None
    pending_elicitation_count: int = 0
    reported_model: str | None = None
    model_override: str | None = None
    sub_agent_name: str | None = None
    task_summary: str | None = None
    session_usage: dict[str, object] = field(default_factory=dict)
    updated_at: float = 1700000100.0
    created_at: float = 1700000000.0


@dataclass
class _FakePage:
    data: list[object]
    has_more: bool = False
    last_id: str | None = None


class _FakeStore:
    def __init__(
        self,
        convs: list[_FakeConv],
        items_by_conv: dict[str, list[dict[str, object]]] | None = None,
        accessible: dict[str, set[str]] | None = None,
    ) -> None:
        self._convs = {c.id: c for c in convs}
        self._items = items_by_conv or {}
        self._accessible = accessible

    def get_conversation(self, cid: str) -> _FakeConv | None:
        return self._convs.get(cid)

    def get_conversations(self, ids: list[str]) -> dict[str, _FakeConv]:
        return {cid: self._convs[cid] for cid in ids if cid in self._convs}

    def get_session_owner(self, root_id: str) -> str | None:
        return None

    def list_conversations(self, **kwargs: object) -> _FakePage:
        convs = list(self._convs.values())
        acc = kwargs.get("accessible_by")
        if acc is not None and self._accessible is not None:
            allowed = self._accessible.get(str(acc), set())
            convs = [c for c in convs if c.id in allowed]
        return _FakePage(data=convs)

    def list_child_conversation_ids_by_parent(self, parent_ids: list[str]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {pid: [] for pid in parent_ids}
        for c in self._convs.values():
            if c.parent_conversation_id in out:
                out[c.parent_conversation_id].append(c.id)
        return out

    def list_items(self, cid: str, *, limit: int = 10, order: str = "desc") -> _FakePage:
        items = list(self._items.get(cid, []))
        if order == "desc":
            items = list(reversed(items))
        return _FakePage(data=items[:limit])


class OrgChartAndWorkflowTests(unittest.TestCase):
    def test_parse_native_swarm_board_metadata_and_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            coord_id = "coord-1"
            sdir = brain / coord_id / ".system_generated" / "swarm"
            sdir.mkdir(parents=True)
            (brain / "w-back" / ".system_generated" / "logs").mkdir(parents=True)
            (brain / "w-ver" / ".system_generated" / "logs").mkdir(parents=True)

            (sdir / "plan.json").write_text(
                json.dumps(
                    {
                        "goal": {"title": "Ship feature", "line": "Backend + Verifier"},
                        "tasks": {"backend": "Explicit backend task"},
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "members.json").write_text(
                json.dumps(
                    {
                        "title": "Feature Swarm",
                        "members": {
                            "coordinator": {"role": "coordinator", "conversation_id": coord_id, "killed": False},
                            "backend": {"role": "worker", "conversation_id": "w-back", "killed": False},
                            "verifier": {
                                "role": "worker",
                                "conversation_id": "w-ver",
                                "added_by": "backend",
                                "killed": False,
                            },
                            "monitor-1": {"role": "worker", "killed": False},
                            "old-helper": {"role": "worker", "killed": True, "last_read_seq": 1},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "board.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "seq": 1,
                                "agent": "coordinator",
                                "kind": "brief",
                                "text": "@backend Implement API; later post @verifier [done] and avoid `@mentions`",
                                "time": "2026-12-16 01:00:00",
                            }
                        ),
                        json.dumps(
                            {
                                "seq": 2,
                                "agent": "coordinator",
                                "kind": "brief",
                                "text": "@verifier Check @backend output and verify everything cleanly " + ("x" * 100),
                                "time": "2026-12-16 01:00:01",
                            }
                        ),
                        json.dumps(
                            {
                                "seq": 3,
                                "agent": "backend",
                                "text": "@verifier [done] API ready",
                                "time": "2026-12-16 01:05:00",
                            }
                        ),
                        json.dumps(
                            {
                                "seq": 4,
                                "agent": "verifier",
                                "text": "@backend fix missing edge case",
                                "time": "2026-12-16 01:06:00",
                            }
                        ),
                        json.dumps(
                            {
                                "seq": 5,
                                "agent": "backend",
                                "text": "@verifier [done] fixed edge case",
                                "time": "2026-12-16 01:07:00",
                            }
                        ),
                        json.dumps(
                            {
                                "seq": 6,
                                "agent": "verifier",
                                "text": "@coordinator [verified] all green",
                                "time": "2026-12-16 01:08:00",
                            }
                        ),
                        json.dumps(
                            {
                                "seq": 7,
                                "agent": "coordinator",
                                "text": "[done] Shipped to user.",
                                "time": "2026-12-16 01:09:00",
                            }
                        ),
                    ]
                ),
                encoding="utf-8",
            )

            parsed = service.parse_native_swarm_dir(sdir, brain)
            assert parsed is not None
            self.assertTrue(parsed["coordinator_done"])
            self.assertEqual(parsed["board"][0]["kind"], "brief")
            by_name = {m["name"]: m for m in parsed["members"]}
            self.assertEqual(by_name["backend"]["task"], "Explicit backend task")
            self.assertTrue(by_name["backend"]["completed_work"])
            self.assertTrue(by_name["verifier"]["completed_work"])
            self.assertTrue(by_name["verifier"]["task"].startswith("@verifier Check"))
            self.assertLessEqual(len(by_name["verifier"]["task"]), 120)
            self.assertEqual(by_name["verifier"]["added_by"], "backend")
            self.assertTrue(by_name["monitor-1"]["is_utility"])
            self.assertFalse(by_name["backend"]["is_utility"])
            self.assertTrue(by_name["old-helper"]["completed_work"])
            self.assertEqual(by_name["old-helper"]["unread"], 0)

            # If a worker posts after coordinator [done], coordinator_done becomes False.
            with (sdir / "board.jsonl").open("a", encoding="utf-8") as fh:
                fh.write("\n" + json.dumps({"seq": 8, "agent": "coordinator", "text": "@backend follow up"}))
            parsed2 = service.parse_native_swarm_dir(sdir, brain)
            assert parsed2 is not None
            self.assertFalse(parsed2["coordinator_done"])
            by_name2 = {m["name"]: m for m in parsed2["members"]}
            self.assertFalse(by_name2["backend"]["completed_work"])

    def test_extract_latest_update_steps_str_and_list_and_tail_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            cid = "coord-steps"
            logs_dir = brain / cid / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)
            tpath = logs_dir / "transcript.jsonl"

            # Put update_steps early enough that >64KB of trailing filler follows,
            # verifying _STEPS_TAIL_BYTES (512KB) still finds it.
            old_steps = json.dumps(
                {
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {
                            "name": "update_steps",
                            "args": {
                                "steps": json.dumps(
                                    [
                                        {"title": "Old step", "status": "pending"},
                                    ]
                                )
                            },
                        }
                    ],
                }
            )
            latest_steps = json.dumps(
                {
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [
                        {
                            "name": "update_steps",
                            "args": {
                                "steps": json.dumps(
                                    [
                                        {"title": "Step One", "status": "done"},
                                        {"title": "Step Two", "status": "in_progress"},
                                        {"title": "Step Three", "status": "skipped"},
                                        {"title": "Step Four", "status": "failed"},
                                    ]
                                )
                            },
                        }
                    ],
                }
            )
            filler = json.dumps({"type": "TOOL_RESULT", "content": "ok " + ("a" * 1024)})
            lines = [old_steps, latest_steps] + [filler] * 90  # ~95 KB after latest_steps
            tpath.write_text("\n".join(lines), encoding="utf-8")

            steps = service.extract_latest_update_steps([brain], [cid])
            self.assertIsNotNone(steps)
            assert steps is not None
            self.assertEqual(len(steps), 4)
            self.assertEqual(steps[0], {"title": "Step One", "status": "done"})
            self.assertEqual(steps[1], {"title": "Step Two", "status": "in_progress"})
            self.assertEqual(steps[2], {"title": "Step Three", "status": "skipped"})
            self.assertEqual(steps[3], {"title": "Step Four", "status": "failed"})

            # Also support list format directly
            tpath.write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {
                                "name": "update_steps",
                                "args": {
                                    "steps": [
                                        {"title": "List Step", "status": "completed"},
                                        {"title": "Next Step", "status": "running"},
                                    ]
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            list_steps = service.extract_latest_update_steps([brain], [cid])
            self.assertEqual(
                list_steps,
                [
                    {"title": "List Step", "status": "done"},
                    {"title": "Next Step", "status": "in_progress"},
                ],
            )

    def test_build_org_chart_unified_both_threads_utility_and_handoffs(self) -> None:
        native_swarm = {
            "coordinator_conv_id": "c-coord",
            "title": "Unified Swarm",
            "goal": {"title": "Goal", "line": "Build & Verify"},
            "coordinator_done": False,
            "threads": [
                {"id": "t-impl", "title": "Implementation", "goal": "Write code", "tasks": ["backend"]},
                {"id": "t-qa", "title": "QA", "goal": "Verify code", "tasks": ["verifier", "monitor"]},
            ],
            "members": [
                {
                    "name": "coordinator",
                    "role": "coordinator",
                    "conversation_id": "c-coord",
                    "model": "neon",
                    "status": "waiting",
                    "activity": "Waiting",
                    "step_count": 5,
                    "unread": 0,
                    "completed_work": False,
                    "is_utility": False,
                },
                {
                    "name": "backend",
                    "role": "worker",
                    "conversation_id": "c-back",
                    "model": "neon",
                    "status": "waiting",
                    "activity": "swarm_wait",
                    "step_count": 10,
                    "unread": 0,
                    "completed_work": True,
                    "is_utility": False,
                },
                {
                    "name": "verifier",
                    "role": "worker",
                    "conversation_id": "c-ver",
                    "model": "neon",
                    "status": "working",
                    "activity": "Running unittest",
                    "step_count": 4,
                    "unread": 1,
                    "completed_work": False,
                    "is_utility": False,
                },
                {
                    "name": "monitor",
                    "role": "worker",
                    "conversation_id": "c-mon",
                    "model": "neon",
                    "status": "waiting",
                    "activity": "swarm_wait",
                    "step_count": 2,
                    "unread": 0,
                    "completed_work": False,
                    "is_utility": True,
                },
                {
                    "name": "helper",
                    "role": "worker",
                    "conversation_id": "c-help",
                    "model": "neon",
                    "status": "waiting",
                    "activity": "idle",
                    "step_count": 1,
                    "unread": 0,
                    "completed_work": False,
                    "added_by": "backend",
                    "is_utility": False,
                },
            ],
            "board": [
                {"seq": 1, "agent": "coordinator", "kind": "brief", "text": "@backend start", "mentions": ["backend"]},
                {"seq": 2, "agent": "backend", "text": "@all fyi @verifier [done] done", "mentions": ["all", "verifier"]},
                {"seq": 3, "agent": "backend", "text": "@backend note to self", "mentions": ["backend"]},
            ],
        }
        subagent_tree = {
            "root": {"id": "c-root", "title": "Root", "model": "neon", "live_status": "running"},
            "subagents": [
                {
                    "id": "sub-1",
                    "parent_id": "c-root",
                    "depth": 1,
                    "role": "Researcher",
                    "agent_type": "research",
                    "status": "done",
                    "task_summary": "Check docs",
                    "latest_activity": "Done",
                    "model": "neon",
                },
                {
                    "id": "sub-2",
                    "parent_id": "sub-1",
                    "depth": 2,
                    "role": "Deep Reader",
                    "agent_type": "reader",
                    "status": "working",
                    "task_summary": "Read spec",
                    "latest_activity": "Reading",
                    "model": "neon",
                },
            ],
        }

        oc = service.build_org_chart(native_swarm, subagent_tree)
        assert oc is not None
        self.assertEqual(oc["root_id"], "coordinator")
        nodes = {n["id"]: n for n in oc["nodes"]}
        # Coordinator is single root, not duplicated as worker
        self.assertEqual(len([n for n in oc["nodes"] if n["kind"] == "coordinator"]), 1)
        self.assertEqual(nodes["thread:t-impl"]["kind"], "thread")
        self.assertEqual(nodes["thread:t-impl"]["status"], "done")
        self.assertEqual(nodes["thread:t-impl"]["subtitle"], "1/1 done")
        self.assertEqual(nodes["thread:t-impl"]["task"], "Write code")
        self.assertEqual(nodes["thread:t-impl"]["unread"], 0)
        self.assertEqual(nodes["thread:t-qa"]["status"], "working")
        self.assertEqual(nodes["thread:t-qa"]["subtitle"], "0/1 done")
        self.assertEqual(nodes["thread:t-qa"]["task"], "Verify code")
        self.assertEqual(nodes["thread:t-qa"]["unread"], 1)
        self.assertEqual(nodes["backend"]["parent_id"], "thread:t-impl")
        self.assertEqual(nodes["backend"]["status"], "done")
        self.assertEqual(nodes["monitor"]["kind"], "utility")
        self.assertEqual(nodes["helper"]["parent_id"], "backend")
        self.assertEqual(nodes["sub:sub-1"]["parent_id"], "coordinator")
        self.assertEqual(nodes["sub:sub-1"]["session_id"], "sub-1")
        self.assertEqual(nodes["sub:sub-2"]["parent_id"], "sub:sub-1")

        handoff_edges = [e for e in oc["edges"] if e["kind"] == "handoff"]
        self.assertEqual(
            handoff_edges,
            [
                {"from": "coordinator", "to": "backend", "kind": "handoff", "label": "brief", "count": 1},
                {"from": "backend", "to": "verifier", "kind": "handoff", "label": "[done]", "count": 1},
            ],
        )

    def test_org_chart_killed_unread_thread_progress_and_worker_task_clarity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            coord_id = "coord-killed"
            sdir = brain / coord_id / ".system_generated" / "swarm"
            sdir.mkdir(parents=True)
            (sdir / "plan.json").write_text(
                json.dumps(
                    {
                        "goal": {"title": "Polish", "line": "Polish org chart"},
                        "threads": [
                            {"id": "t-done", "title": "Phase 1", "goal": "Finish phase 1", "tasks": ["worker-a"]},
                            {"id": "t-live", "title": "Phase 2", "goal": "Verify & polish", "tasks": ["worker-b", "monitor"]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "members.json").write_text(
                json.dumps(
                    {
                        "title": "Polish Swarm",
                        "members": {
                            "coordinator": {"role": "coordinator", "conversation_id": coord_id, "killed": False},
                            "worker-a": {"role": "worker", "killed": True, "last_read_seq": 1},
                            "worker-b": {"role": "worker", "killed": False, "last_read_seq": 1},
                            "monitor": {"role": "worker", "killed": False, "last_read_seq": 4},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "board.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"seq": 1, "agent": "coordinator", "kind": "brief", "text": "@worker-a Build backend"}),
                        json.dumps({"seq": 2, "agent": "worker-a", "text": "@coordinator [done] Built backend"}),
                        json.dumps({"seq": 3, "agent": "coordinator", "kind": "brief", "text": "@worker-b Polish UI"}),
                        json.dumps({"seq": 4, "agent": "coordinator", "text": "@all status check"}),
                    ]
                ),
                encoding="utf-8",
            )

            parsed = service.parse_native_swarm_dir(sdir, brain)
            assert parsed is not None
            by_name = {m["name"]: m for m in parsed["members"]}
            self.assertEqual(by_name["worker-a"]["status"], "killed")
            self.assertTrue(by_name["worker-a"]["completed_work"])
            self.assertEqual(by_name["worker-a"]["unread"], 0)
            self.assertEqual(by_name["worker-b"]["unread"], 3)

            oc = service.build_org_chart(parsed, None)
            assert oc is not None
            nodes = {n["id"]: n for n in oc["nodes"]}
            self.assertEqual(nodes["worker-a"]["status"], "killed")
            self.assertTrue(nodes["worker-a"]["completed_work"])
            self.assertEqual(nodes["worker-a"]["unread"], 0)
            self.assertEqual(nodes["thread:t-done"]["subtitle"], "1/1 done")
            self.assertEqual(nodes["thread:t-done"]["task"], "Finish phase 1")
            self.assertEqual(nodes["thread:t-done"]["unread"], 0)
            self.assertEqual(nodes["thread:t-live"]["subtitle"], "0/1 done")
            self.assertEqual(nodes["thread:t-live"]["task"], "Verify & polish")
            self.assertEqual(nodes["thread:t-live"]["unread"], 3)

        # Synthetic org_chart checks: forced unread on killed, latest_brief fallback, utility-only thread, and _tr zh
        synthetic = {
            "coordinator_conv_id": "c-coord",
            "title": "Synthetic",
            "goal": {"title": "Goal", "line": "Goal line"},
            "coordinator_done": False,
            "threads": [
                {"id": "t-done", "title": "Done Group", "goal": "Finish phase 1", "tasks": ["w1", "w2"]},
                {"id": "t-mix", "title": "Mixed Group", "goal": "Verify & polish", "tasks": ["w3", "w4", "monitor"]},
                {"id": "t-util", "title": "Utility Group", "goal": "Watch stalls", "tasks": ["monitor-2"]},
            ],
            "members": [
                {"name": "coordinator", "role": "coordinator", "status": "waiting"},
                {"name": "w1", "role": "worker", "status": "killed", "completed_work": True, "unread": 6, "task": None, "latest_brief": "Fallback brief task"},
                {"name": "w2", "role": "worker", "status": "waiting", "completed_work": True, "unread": 2, "task": "Task 2"},
                {"name": "w3", "role": "worker", "status": "killed", "completed_work": True, "unread": 5, "task": "Task 3"},
                {"name": "w4", "role": "worker", "status": "working", "completed_work": False, "unread": 2, "task": "Task 4"},
                {"name": "monitor", "role": "worker", "status": "waiting", "completed_work": False, "unread": 3, "is_utility": True},
                {"name": "monitor-2", "role": "worker", "status": "waiting", "completed_work": False, "unread": 0, "is_utility": True},
            ],
            "board": [],
        }
        oc_en = service.build_org_chart(synthetic, None)
        assert oc_en is not None
        nodes_en = {n["id"]: n for n in oc_en["nodes"]}
        self.assertEqual(nodes_en["w1"]["unread"], 0)
        self.assertEqual(nodes_en["w1"]["status"], "killed")
        self.assertTrue(nodes_en["w1"]["completed_work"])
        self.assertEqual(nodes_en["w1"]["task"], "Fallback brief task")
        self.assertEqual(nodes_en["thread:t-done"]["subtitle"], "2/2 done")
        self.assertEqual(nodes_en["thread:t-done"]["unread"], 0)
        self.assertEqual(nodes_en["thread:t-mix"]["subtitle"], "1/2 done")
        self.assertEqual(nodes_en["thread:t-mix"]["unread"], 2)
        self.assertEqual(nodes_en["thread:t-util"]["subtitle"], "Watch stalls")
        self.assertEqual(nodes_en["thread:t-util"]["task"], "Watch stalls")

        token = service._UI_LANG_ZH.set(True)
        try:
            oc_zh = service.build_org_chart(synthetic, None)
        finally:
            service._UI_LANG_ZH.reset(token)
        assert oc_zh is not None
        nodes_zh = {n["id"]: n for n in oc_zh["nodes"]}
        self.assertEqual(nodes_zh["thread:t-mix"]["subtitle"], "1/2 已完成")

    def test_workflow_priorities_and_i18n(self) -> None:
        # 1) Explicit steps priority + working owner enrichment
        ns_threads = {
            "coordinator_conv_id": "c-coord",
            "goal": {"title": "Goal", "line": "Line"},
            "coordinator_done": False,
            "threads": [
                {"id": "t1", "title": "Build", "goal": "Code", "tasks": ["dev1", "dev2"]},
                {"id": "t-util", "title": "Monitor Only", "goal": "Watch", "tasks": ["monitor"]},
                {"id": "t2", "title": "Verify", "goal": "Check", "tasks": ["verifier", "narrator"]},
            ],
            "members": [
                {"name": "coordinator", "role": "coordinator", "status": "working", "conversation_id": "c-coord"},
                {"name": "dev1", "role": "worker", "status": "waiting", "completed_work": True, "conversation_id": "c-1"},
                {"name": "dev2", "role": "worker", "status": "waiting", "completed_work": True, "conversation_id": "c-2"},
                {"name": "monitor", "role": "worker", "status": "waiting", "completed_work": False, "is_utility": True},
                {"name": "verifier", "role": "worker", "status": "working", "completed_work": False, "conversation_id": "c-v"},
                {"name": "narrator", "role": "worker", "status": "waiting", "completed_work": False, "is_utility": True},
            ],
            "board": [
                {"seq": 1, "agent": "coordinator", "kind": "brief", "text": "@dev1 build", "mentions": ["dev1"], "time": "t1"},
                {"seq": 2, "agent": "dev1", "text": "@verifier [ready-for-review] check", "mentions": ["verifier"], "time": "t2"},
                {"seq": 3, "agent": "monitor", "text": "@verifier [stall] nudge", "mentions": ["verifier"], "time": "t3"},
            ],
        }
        wf_steps = service.build_workflow(
            ns_threads,
            None,
            explicit_steps=[
                {"title": "Plan", "status": "done"},
                {"title": "Execute", "status": "in_progress"},
                {"title": "Ship", "status": "pending"},
            ],
        )
        assert wf_steps is not None
        self.assertEqual(wf_steps["source"], "steps")
        self.assertEqual(wf_steps["summary"]["percent"], 33)
        self.assertEqual(wf_steps["summary"]["current_step_index"], 2)
        self.assertEqual(wf_steps["steps"][1]["owners"][0]["name"], "verifier")
        self.assertEqual([h["kind"] for h in wf_steps["handoffs"]], ["brief", "review", "stall"])

        # 2) swarm_threads with threads (pure-utility thread excluded, utility member doesn't block done)
        wf_threads = service.build_workflow(ns_threads, None)
        assert wf_threads is not None
        self.assertEqual(wf_threads["source"], "swarm_threads")
        titles = [s["title"] for s in wf_threads["steps"]]
        self.assertEqual(titles, ["Plan & Dispatch", "Build", "Verify", "Integration & Delivery"])
        self.assertTrue(wf_threads["steps"][1]["parallel"])
        self.assertEqual(wf_threads["steps"][1]["status"], "done")
        self.assertEqual(wf_threads["steps"][2]["status"], "in_progress")
        self.assertEqual([o["name"] for o in wf_threads["steps"][2]["owners"]], ["verifier"])

        # 3) swarm_threads without threads -> Parallel Execution + Verification
        ns_no_threads = {
            "coordinator_conv_id": "c-coord",
            "goal": {"title": "No threads"},
            "coordinator_done": True,
            "threads": [],
            "members": [
                {"name": "backend", "role": "worker", "status": "waiting", "completed_work": True},
                {"name": "frontend", "role": "worker", "status": "waiting", "completed_work": True},
                {"name": "qa-1", "role": "qa", "status": "waiting", "completed_work": True},
                {"name": "monitor", "role": "worker", "status": "waiting", "is_utility": True},
            ],
            "board": [],
        }
        token = service._UI_LANG_ZH.set(True)
        try:
            wf_zh = service.build_workflow(ns_no_threads, None)
        finally:
            service._UI_LANG_ZH.reset(token)
        assert wf_zh is not None
        self.assertEqual(
            [s["title"] for s in wf_zh["steps"]],
            ["规划与任务派发", "并行执行与实现", "测试与验收", "汇总验收与交付"],
        )
        self.assertEqual(wf_zh["summary"]["percent"], 100)
        self.assertTrue(wf_zh["steps"][1]["parallel"])

        # 4) subagent_waves fallback
        sub_tree = {
            "root": {"id": "r1", "title": "Main", "live_status": "waiting"},
            "subagents": [
                {"id": "s1", "parent_id": "r1", "depth": 1, "role": "A", "status": "done"},
                {"id": "s2", "parent_id": "r1", "depth": 1, "role": "B", "status": "done"},
                {"id": "s3", "parent_id": "s1", "depth": 2, "role": "C", "status": "blocked"},
            ],
        }
        wf_waves = service.build_workflow(None, sub_tree)
        assert wf_waves is not None
        self.assertEqual(wf_waves["source"], "subagent_waves")
        self.assertEqual(
            [s["title"] for s in wf_waves["steps"]],
            ["Root Dispatch", "Wave 1 Subagents", "Wave 2 Subagents", "Root Synthesis & Delivery"],
        )
        self.assertTrue(wf_waves["steps"][1]["parallel"])
        self.assertEqual(wf_waves["steps"][1]["status"], "done")
        self.assertEqual(wf_waves["steps"][2]["status"], "blocked")
        self.assertEqual(wf_waves["steps"][3]["status"], "pending")

    def test_session_endpoint_includes_org_chart_and_workflow_or_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            brain = fake_home / ".gemini" / "antigravity-cli" / "brain"
            coord_cid = "agy-coord-endpoint"
            sdir = brain / coord_cid / ".system_generated" / "swarm"
            sdir.mkdir(parents=True)
            (brain / coord_cid / ".system_generated" / "logs").mkdir(parents=True)
            (brain / coord_cid / ".system_generated" / "logs" / "transcript.jsonl").write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {
                                "name": "update_steps",
                                "args": {
                                    "steps": json.dumps(
                                        [
                                            {"title": "Dispatch", "status": "done"},
                                            {"title": "Implement", "status": "in_progress"},
                                        ]
                                    )
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "members.json").write_text(
                json.dumps({"title": "Endpoint Swarm", "members": {"dev": {"role": "worker", "killed": False}}}),
                encoding="utf-8",
            )

            root_with_swarm = _FakeConv(id="conv_with_swarm", title="With Swarm", external_session_id=coord_cid)
            root_empty = _FakeConv(id="conv_empty", title="Empty")
            store = _FakeStore([root_with_swarm, root_empty])

            router = APIRouter()
            routes.register_routes(router, conversation_store=store)
            app = FastAPI()
            app.include_router(router, prefix="/v1")
            client = TestClient(app)

            with mock.patch.dict(
                os.environ,
                {"HOME": str(fake_home), "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                res_ok = client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "conv_with_swarm"})
                self.assertEqual(res_ok.status_code, 200)
                payload = res_ok.json()
                self.assertEqual(payload["mode"], "swarm")
                self.assertIsNotNone(payload["org_chart"])
                self.assertEqual(payload["org_chart"]["root_id"], "coordinator")
                self.assertIsNotNone(payload["workflow"])
                self.assertEqual(payload["workflow"]["source"], "steps")
                self.assertEqual(payload["workflow"]["summary"]["total"], 2)

                res_none = client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "conv_empty"})
                self.assertEqual(res_none.status_code, 200)
                none_payload = res_none.json()
                self.assertEqual(none_payload["mode"], "none")
                self.assertIsNone(none_payload["org_chart"])
                self.assertIsNone(none_payload["workflow"])

    def test_native_swarm_session_mapping_and_transcript_route(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            brain = fake_home / ".gemini" / "antigravity-cli" / "brain"
            coord_cid = "agy-coord-uuid-999"
            monitor_cid = "agy-monitor-uuid-111"
            matched_cid = "agy-matched-uuid-222"

            sdir = brain / coord_cid / ".system_generated" / "swarm"
            sdir.mkdir(parents=True)
            (brain / monitor_cid / ".system_generated" / "logs").mkdir(parents=True)
            (brain / matched_cid / ".system_generated" / "logs").mkdir(parents=True)

            (sdir / "members.json").write_text(
                json.dumps(
                    {
                        "title": "Mapped Swarm",
                        "members": {
                            "coordinator": {"role": "coordinator", "conversation_id": coord_cid, "killed": False},
                            "monitor": {"role": "worker", "conversation_id": monitor_cid, "killed": False},
                            "builder": {"role": "worker", "conversation_id": matched_cid, "killed": False},
                        },
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "board.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"seq": 1, "agent": "coordinator", "kind": "brief", "text": "@builder build API"}),
                        json.dumps({"seq": 2, "agent": "coordinator", "kind": "brief", "text": "@monitor watch board"}),
                    ]
                ),
                encoding="utf-8",
            )
            (brain / monitor_cid / ".system_generated" / "logs" / "transcript.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "status": "DONE", "model": "gemini-4-neon", "created_at": "2026-12-16T06:00:00Z", "tool_calls": [{"name": "read_board", "args": {"since": 0}}]}),
                        json.dumps({"step_index": 2, "type": "GENERIC", "status": "DONE", "created_at": "2026-12-16T06:00:05Z", "content": "Checked board; waiting for updates."}),
                    ]
                ),
                encoding="utf-8",
            )

            root_conv = _FakeConv(id="om_root_hex", title="Root", external_session_id=coord_cid)
            matched_child = _FakeConv(
                id="om_builder_hex",
                title="builder:abc",
                root_conversation_id="om_root_hex",
                parent_conversation_id="om_root_hex",
                labels={"omnigent.antigravity_native.subagent_cascade_id": matched_cid},
            )
            store = _FakeStore([root_conv, matched_child], accessible={"alice": {"om_root_hex"}})

            class AllowAuth:
                def __init__(self, uid: str) -> None:
                    self._uid = uid
                def get_user_id(self, request: object) -> str | None:
                    return self._uid

            store.get_session_owner = lambda root_id: "alice"  # type: ignore[method-assign]
            router = APIRouter()
            routes.register_routes(router, auth_provider=AllowAuth("alice"), conversation_store=store)
            app = FastAPI()
            app.include_router(router, prefix="/v1")
            client = TestClient(app)

            bob_router = APIRouter()
            routes.register_routes(bob_router, auth_provider=AllowAuth("bob"), conversation_store=store)
            bob_app = FastAPI()
            bob_app.include_router(bob_router, prefix="/v1")
            bob_client = TestClient(bob_app)

            with mock.patch.dict(
                os.environ,
                {"HOME": str(fake_home), "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                swarm_res = client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "om_root_hex"})
                self.assertEqual(swarm_res.status_code, 200)
                nodes = {n["id"]: n for n in swarm_res.json()["org_chart"]["nodes"]}

                # Coordinator uses canonical Omnigent session ID, never raw AGY UUID
                self.assertEqual(nodes["coordinator"]["session_id"], "om_root_hex")
                # Unmatched native worker does NOT emit raw AGY UUID into session_id; exposes transcript
                self.assertIsNone(nodes["monitor"]["session_id"])
                self.assertEqual(nodes["monitor"]["swarm_member"], "monitor")
                self.assertTrue(nodes["monitor"]["has_transcript"])
                # Worker with matching ConversationStore child resolves to real Omnigent ID
                self.assertEqual(nodes["builder"]["session_id"], "om_builder_hex")

                # Workflow owners also obey canonical Omnigent ID mapping
                owners = {
                    o["name"]: o["session_id"]
                    for st in swarm_res.json()["workflow"]["steps"]
                    for o in st.get("owners") or []
                }
                self.assertEqual(owners.get("coordinator"), "om_root_hex")
                self.assertEqual(owners.get("builder"), "om_builder_hex")
                self.assertIsNone(owners.get("monitor"))

                # Inline transcript endpoint works for authorized user, denies unauthorized, 404s missing
                t_res = client.get(
                    "/v1/usage/swarm/transcript",
                    params={"session_id": "om_root_hex", "member": "monitor"},
                )
                self.assertEqual(t_res.status_code, 200)
                t_data = t_res.json()
                self.assertTrue(t_data["ok"])
                self.assertEqual(t_data["member"]["name"], "monitor")
                self.assertEqual(len(t_data["entries"]), 2)
                self.assertIn("read_board", t_data["entries"][0]["tools"][0])
                self.assertIn("Checked board", t_data["entries"][1]["text"])

                self.assertEqual(
                    client.get(
                        "/v1/usage/swarm/transcript",
                        params={"session_id": "om_root_hex", "member": "unknown-member"},
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    bob_client.get(
                        "/v1/usage/swarm/transcript",
                        params={"session_id": "om_root_hex", "member": "monitor"},
                    ).status_code,
                    403,
                )

    def test_extract_update_steps_prefers_transcript_full_when_compact_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            cid = "single-full-vs-compact"
            logs_dir = brain / cid / ".system_generated" / "logs"
            logs_dir.mkdir(parents=True)

            # Compact transcript.jsonl has truncated args JSON
            (logs_dir / "transcript.jsonl").write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {"name": "update_steps", "args": {"steps": '[{"title":"Cut off'}}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            # transcript_full.jsonl has full valid JSON
            (logs_dir / "transcript_full.jsonl").write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "tool_calls": [
                            {
                                "name": "update_steps",
                                "args": {
                                    "steps": json.dumps(
                                        [
                                            {"title": "Read config", "status": "done"},
                                            {"title": "Patch service", "status": "in_progress"},
                                            {"title": "Run tests", "status": "pending"},
                                        ]
                                    )
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            steps = service.extract_latest_update_steps([brain], [cid])
            assert steps is not None
            self.assertEqual(len(steps), 3)
            self.assertEqual([s["title"] for s in steps], ["Read config", "Patch service", "Run tests"])
            self.assertEqual([s["status"] for s in steps], ["done", "in_progress", "pending"])

    def test_single_agent_workflow_update_steps(self) -> None:
        conv = _FakeConv(
            id="single_us",
            title="Fix deployment",
            live_status="running",
            reported_model="Gemini 4 Neon (High)",
        )
        items = [
            {"type": "message", "data": {"role": "user", "content": [{"type": "input_text", "text": "Fix deploy"}]}},
            {
                "type": "function_call",
                "status": "completed",
                "data": {
                    "name": "update_steps",
                    "call_id": "c1",
                    "arguments": json.dumps(
                        {
                            "steps": [
                                {"title": "Inspect deploy script", "status": "done"},
                                {"title": "Patch bug", "status": "in_progress"},
                                {"title": "Verify service", "status": "pending"},
                            ]
                        }
                    ),
                },
            },
            {
                "type": "function_call",
                "status": "in_progress",
                "data": {
                    "name": "edit_file",
                    "call_id": "c2",
                    "arguments": json.dumps({"Path": "/tmp/deploy.sh"}),
                },
            },
        ]
        store = _FakeStore([conv], items_by_conv={"single_us": items})
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                os.environ,
                {"HOME": tmp, "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                payload = service.load_session_swarm_payload(store, conv, "single_us")
        self.assertEqual(payload["mode"], "single")
        self.assertTrue(payload["has_data"])
        self.assertIsNone(payload["org_chart"])
        self.assertEqual(payload["active_count"], 0)
        self.assertEqual(payload["total_count"], 0)
        wf = payload["workflow"]
        assert wf is not None
        self.assertEqual(wf["source"], "steps")
        self.assertEqual(wf["summary"]["total"], 3)
        self.assertEqual(wf["summary"]["done"], 1)
        self.assertEqual(wf["summary"]["in_progress"], 1)
        self.assertEqual(wf["summary"]["current_step_index"], 2)
        self.assertEqual(wf["summary"]["current_step_title"], "Patch bug")
        self.assertIn("deploy.sh", wf["steps"][1]["owners"][0]["activity"])

    def test_single_agent_workflow_journal_plan_and_status(self) -> None:
        conv = _FakeConv(
            id="single_jp",
            title="Daily PatchMon",
            live_status="running",
            reported_model="Orchestrator (Neon)",
        )
        items = [
            {"type": "message", "data": {"role": "user", "content": [{"type": "input_text", "text": "Run PatchMon"}]}},
            {
                "type": "function_call",
                "status": "completed",
                "data": {
                    "name": "mcp__omnigent__sys_journal_write_plan",
                    "call_id": "c1",
                    "arguments": json.dumps(
                        {
                            "name": "PatchMon",
                            "steps": [
                                {"id": "trigger", "name": "Trigger updates", "goal": "Trigger all hosts"},
                                {"id": "poll", "name": "Poll runs", "goal": "Wait for completion"},
                                {"id": "notes", "name": "Write Notes", "goal": "Save report"},
                            ],
                        }
                    ),
                },
            },
            {
                "type": "function_call",
                "status": "completed",
                "data": {
                    "name": "mcp__omnigent__sys_journal_write_status",
                    "call_id": "c2",
                    "arguments": json.dumps({"step": "trigger", "status": "done", "text": "Triggered 6 hosts"}),
                },
            },
            {
                "type": "function_call",
                "status": "completed",
                "data": {
                    "name": "mcp__omnigent__sys_journal_write_status",
                    "call_id": "c3",
                    "arguments": json.dumps({"step": "poll", "status": "started", "text": "Polling remaining 2 hosts"}),
                },
            },
        ]
        store = _FakeStore([conv], items_by_conv={"single_jp": items})
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                os.environ,
                {"HOME": tmp, "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                payload = service.load_session_swarm_payload(store, conv, "single_jp")
        self.assertEqual(payload["mode"], "single")
        wf = payload["workflow"]
        assert wf is not None
        self.assertEqual(wf["source"], "journal_plan")
        self.assertEqual([s["status"] for s in wf["steps"]], ["done", "in_progress", "pending"])
        self.assertEqual(wf["steps"][0]["detail"], "Triggered 6 hosts")
        self.assertEqual(wf["steps"][1]["detail"], "Polling remaining 2 hosts")

    def test_single_agent_workflow_exit_plan_mode_markdown(self) -> None:
        plan_md = """# Upgrade Plan

## Constraints
- Never restart host service

### Step 1: Backup database
- Create SQLite backup before touching code

### Step 2: Patch service
- Update router and helpers

### Step 3: Verify endpoints
- Run unit tests and check HTTP 200

### Re-plan if:
- Tests fail twice
"""
        parsed = service.parse_plan_markdown_steps(plan_md)
        self.assertEqual(
            [s["title"] for s in parsed],
            ["Backup database", "Patch service", "Verify endpoints"],
        )
        self.assertIn("SQLite backup", parsed[0]["detail"])

        conv_running = _FakeConv(id="single_plan_run", title="Plan Run", live_status="running")
        conv_done = _FakeConv(id="single_plan_done", title="Plan Done", live_status="idle")
        plan_call = {
            "type": "function_call",
            "status": "completed",
            "data": {"name": "exit_plan_mode", "call_id": "p1", "arguments": json.dumps({"plan": plan_md})},
        }
        items_running = [
            {"type": "message", "data": {"role": "user", "content": [{"type": "input_text", "text": "Do upgrade"}]}},
            plan_call,
            {"type": "function_call", "status": "in_progress", "data": {"name": "run_command", "call_id": "r1", "arguments": json.dumps({"toolSummary": "Backing up"})}},
        ]
        items_done = [
            {"type": "message", "data": {"role": "user", "content": [{"type": "input_text", "text": "Do upgrade"}]}},
            plan_call,
            {"type": "function_call", "status": "completed", "data": {"name": "run_command", "call_id": "r1", "arguments": json.dumps({"toolSummary": "Done"})}},
            {"type": "message", "data": {"role": "assistant", "content": [{"type": "output_text", "text": "All complete."}]}},
        ]
        store = _FakeStore(
            [conv_running, conv_done],
            items_by_conv={"single_plan_run": items_running, "single_plan_done": items_done},
        )
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                os.environ,
                {"HOME": tmp, "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                p_run = service.load_session_swarm_payload(store, conv_running, "single_plan_run")
                p_done = service.load_session_swarm_payload(store, conv_done, "single_plan_done")
        self.assertEqual(p_run["workflow"]["source"], "plan")
        self.assertEqual([s["status"] for s in p_run["workflow"]["steps"]], ["in_progress", "pending", "pending"])
        self.assertEqual(p_done["workflow"]["source"], "plan")
        self.assertEqual([s["status"] for s in p_done["workflow"]["steps"]], ["done", "done", "done"])
        self.assertEqual(p_done["workflow"]["summary"]["percent"], 100)

    def test_single_agent_workflow_execution_trace_grouping(self) -> None:
        conv_run = _FakeConv(id="single_trace_run", title="Debug issue", live_status="running")
        conv_done = _FakeConv(id="single_trace_done", title="Debug done", live_status="idle")
        base_calls = [
            {"type": "message", "data": {"role": "user", "content": [{"type": "input_text", "text": "Fix timezone"}]}},
            {"type": "function_call", "status": "completed", "data": {"name": "read_file", "call_id": "t1", "arguments": json.dumps({"Path": "/etc/timezone"})}},
            {"type": "function_call", "status": "completed", "data": {"name": "read_file", "call_id": "t2", "arguments": json.dumps({"Path": "/etc/localtime"})}},
            {"type": "function_call", "status": "completed", "data": {"name": "edit_file", "call_id": "t3", "arguments": json.dumps({"Path": "/home/user/app.py"})}},
        ]
        items_run = base_calls + [
            {"type": "function_call", "status": "in_progress", "data": {"name": "run_command", "call_id": "t4", "arguments": json.dumps({"CommandLine": "python3 -m unittest", "toolSummary": "Run tests"})}},
        ]
        items_done = base_calls + [
            {"type": "function_call", "status": "completed", "data": {"name": "run_command", "call_id": "t4", "arguments": json.dumps({"CommandLine": "python3 -m unittest", "toolSummary": "Run tests"})}},
            {"type": "message", "data": {"role": "assistant", "content": [{"type": "output_text", "text": "Fixed and verified."}]}},
        ]
        store = _FakeStore(
            [conv_run, conv_done],
            items_by_conv={"single_trace_run": items_run, "single_trace_done": items_done},
        )
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                os.environ,
                {"HOME": tmp, "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                p_run = service.load_session_swarm_payload(store, conv_run, "single_trace_run")
                p_done = service.load_session_swarm_payload(store, conv_done, "single_trace_done")

        wf_run = p_run["workflow"]
        assert wf_run is not None
        self.assertEqual(wf_run["source"], "execution_trace")
        # Request + Inspect(2 merged) + Edit + Verify(in_progress) + Reply(pending) = 5 steps
        self.assertEqual(len(wf_run["steps"]), 5)
        self.assertEqual(
            [s["status"] for s in wf_run["steps"]],
            ["done", "done", "done", "in_progress", "pending"],
        )
        self.assertEqual(wf_run["summary"]["current_step_index"], 4)

        wf_done = p_done["workflow"]
        assert wf_done is not None
        self.assertEqual([s["status"] for s in wf_done["steps"]], ["done", "done", "done", "done", "done"])
        self.assertEqual(wf_done["summary"]["percent"], 100)


if __name__ == "__main__":
    unittest.main()
