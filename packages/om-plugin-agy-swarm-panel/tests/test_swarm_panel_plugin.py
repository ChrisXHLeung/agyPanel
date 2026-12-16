from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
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

from om_plugin_agy_swarm_panel import cli, installer, routes, service, widget  # noqa: E402


def _assert_widget_i18n(testcase: unittest.TestCase, js: str) -> None:
    """Every visible Chinese literal must be wrapped in omT(zh, en) and follow navigator.languages."""
    cjk = re.compile(r"[\u4e00-\u9fff]")
    testcase.assertIn("const OM_LANG_ZH", js)
    testcase.assertIn("const omT = (zh, en) => (OM_LANG_ZH ? zh : en);", js)
    for lineno, line in enumerate(js.splitlines(), 1):
        if not cjk.search(line):
            continue
        testcase.assertIn("omT(", line, msg=f"unwrapped Chinese text at JS line {lineno}: {line.strip()}")
        for match in re.finditer(r"omT\((\"[^\"]*\"|`[^`]*`), (\"[^\"]*\"|`[^`]*`)\)", line):
            testcase.assertFalse(cjk.search(match.group(2)), msg=f"English fallback contains Chinese: {line.strip()}")
    start = js.index("const OM_LANG_ZH")
    end = js.index("\n", js.index("const omT"))
    snippet = js[start:end]
    script = (
        "const results = [];\n"
        "for (const langs of [['zh-CN', 'en'], ['zh-TW'], ['en-US', 'zh-CN'], ['fr-FR'], []]) {\n"
        "  Object.defineProperty(globalThis, 'navigator', { value: { languages: langs, language: langs[0] || 'en-US' }, configurable: true, writable: true });\n"
        "  results.push((() => {\n" + snippet + "\n    return omT('zh', 'en');\n  })());\n"
        "}\n"
        "console.log(JSON.stringify(results));\n"
    )
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
    testcase.assertEqual(proc.returncode, 0, msg=proc.stderr)
    testcase.assertEqual(json.loads(proc.stdout), ["zh", "zh", "en", "en", "en"])


ORIG_DIR = Path("/home/chris/.omnigent/hotfix/orig-0.26.0")


@dataclass
class FakeConversation:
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
class FakePage:
    data: list[object]
    has_more: bool = False
    last_id: str | None = None


class FakeConversationStore:
    def __init__(
        self,
        conversations: list[FakeConversation],
        *,
        owners: dict[str, str] | None = None,
        accessible: dict[str, set[str]] | None = None,
        items_by_conv: dict[str, list[dict[str, object]]] | None = None,
    ) -> None:
        self._convs = {c.id: c for c in conversations}
        self._owners = owners or {}
        self._accessible = accessible or {}
        self._items = items_by_conv or {}

    def get_conversation(self, cid: str) -> FakeConversation | None:
        return self._convs.get(cid)

    def get_conversations(self, ids: list[str]) -> dict[str, FakeConversation]:
        return {cid: self._convs[cid] for cid in ids if cid in self._convs}

    def get_session_owner(self, root_id: str) -> str | None:
        return self._owners.get(root_id)

    def list_conversations(
        self,
        *,
        limit: int = 200,
        after: str | None = None,
        accessible_by: str | None = None,
        order: str = "desc",
        sort_by: str = "updated_at",
    ) -> FakePage:
        convs = [c for c in self._convs.values() if c.parent_conversation_id is None]
        if accessible_by is not None:
            allowed = self._accessible.get(accessible_by, set())
            convs = [c for c in convs if c.id in allowed]
        convs.sort(key=lambda c: c.updated_at, reverse=(order == "desc"))
        return FakePage(data=convs[:limit], has_more=False, last_id=None)

    def list_child_conversation_ids_by_parent(
        self, parent_ids: list[str]
    ) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {pid: [] for pid in parent_ids}
        for conv in self._convs.values():
            if conv.parent_conversation_id in out:
                out[conv.parent_conversation_id].append(conv.id)
        return out

    def list_items(
        self, cid: str, *, limit: int = 10, order: str = "desc"
    ) -> FakePage:
        items = list(self._items.get(cid, []))
        if order == "desc":
            items = list(reversed(items))
        return FakePage(data=items[:limit], has_more=False, last_id=None)


class SwarmServiceTests(unittest.TestCase):
    def test_no_hardcoded_user_home_in_src(self) -> None:
        for py_file in (SRC_ROOT / "om_plugin_agy_swarm_panel").glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn("/home/chris", content, f"Hardcoded path in {py_file}")

    def test_parse_transcript_member_state_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp) / "transcript.jsonl"
            killed_state = service.parse_transcript_member_state(tpath, killed=True)
            self.assertEqual(killed_state["status"], "killed")

            missing_state = service.parse_transcript_member_state(tpath, wake_mode="mention")
            self.assertEqual(missing_state["status"], "waiting")
            self.assertIn("mention", missing_state["activity"])

            tpath.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "PLANNER_RESPONSE",
                                "model": "gemini-pro-orchestrator-neon",
                                "step_index": 3,
                                "created_at": "2026-12-16T00:00:00Z",
                                "tool_calls": [
                                    {"name": "swarm_wait", "args": {"since": 2}}
                                ],
                            }
                        ),
                        json.dumps({"type": "TOOL_RESULT", "status": "DONE", "step_index": 4}),
                    ]
                ),
                encoding="utf-8",
            )
            waiting_state = service.parse_transcript_member_state(tpath)
            self.assertEqual(waiting_state["status"], "waiting")
            self.assertEqual(waiting_state["model"], "gemini-pro-orchestrator-neon")
            self.assertEqual(waiting_state["step_count"], 5)
            self.assertIn("swarm_wait", waiting_state["activity"])

            tpath.write_text(
                json.dumps(
                    {
                        "type": "PLANNER_RESPONSE",
                        "status": "RUNNING",
                        "step_index": 1,
                        "tool_calls": [
                            {"name": "run_command", "args": {"toolSummary": "Run tests"}}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            working_state = service.parse_transcript_member_state(tpath)
            self.assertEqual(working_state["status"], "working")
            self.assertIn("Run tests", working_state["activity"])

    def test_parse_native_swarm_dir_and_dynamic_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            data_dir = tmp_path / "omnigent-data"
            bridge_id = "bridge-xyz"
            digest = hashlib.sha256(bridge_id.encode("utf-8")).hexdigest()[:32]
            brain_root = (
                data_dir
                / "antigravity-native"
                / digest
                / "agy-home"
                / ".gemini"
                / "antigravity-cli"
                / "brain"
            )
            coord_id = "coord-uuid-1"
            worker_id = "worker-uuid-1"
            swarm_dir = brain_root / coord_id / ".system_generated" / "swarm"
            swarm_dir.mkdir(parents=True)
            (brain_root / worker_id / ".system_generated" / "logs").mkdir(parents=True)

            (swarm_dir / "plan.json").write_text(
                json.dumps(
                    {
                        "goal": {"title": "Build plugins", "line": "3 packages"},
                        "threads": [
                            {
                                "id": "t1",
                                "title": "Packages",
                                "goal": "Create packages",
                                "tasks": ["pkg-swarm"],
                            }
                        ],
                        "tasks": {"pkg-swarm": "Own swarm panel"},
                    }
                ),
                encoding="utf-8",
            )
            (swarm_dir / "members.json").write_text(
                json.dumps(
                    {
                        "title": "omPlugin Swarm",
                        "members": {
                            "pkg-swarm": {
                                "role": "worker",
                                "conversation_id": worker_id,
                                "model": "gemini-4",
                                "wake_mode": "mention",
                                "last_read_seq": 1,
                                "killed": False,
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            (swarm_dir / "board.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"seq": 1, "agent": "coordinator", "text": "@pkg-swarm start", "time": 1700000010}),
                        json.dumps({"seq": 2, "agent": "pkg-swarm", "text": "@verifier [done] ok", "time": 1700000020}),
                    ]
                ),
                encoding="utf-8",
            )
            (brain_root / worker_id / ".system_generated" / "logs" / "transcript.jsonl").write_text(
                json.dumps({"type": "USER_INPUT", "step_index": 0}),
                encoding="utf-8",
            )

            conv = FakeConversation(
                id="conv_root",
                external_session_id=coord_id,
                labels={"omnigent.antigravity_native.bridge_id": bridge_id},
            )
            with mock.patch.dict(
                os.environ,
                {"HOME": str(fake_home), "OMNIGENT_DATA_DIR": str(data_dir)},
                clear=False,
            ):
                roots = service._candidate_brain_roots(conv)
                self.assertIn(brain_root.resolve(), roots)
                parsed = service._find_native_swarm_for_conversation(conv, brain_roots=roots)

            self.assertIsNotNone(parsed)
            assert parsed is not None
            self.assertEqual(parsed["title"], "omPlugin Swarm")
            self.assertEqual(parsed["counts"]["working"], 1)
            self.assertEqual(parsed["board_total"], 2)
            self.assertEqual(parsed["board"][1]["mentions"], ["verifier"])
            self.assertEqual(parsed["members"][0]["unread"], 1)
            self.assertEqual(parsed["members"][0]["task"], "Own swarm panel")


class SwarmRoutesAndWidgetTests(unittest.TestCase):
    def _build_store_and_client(
        self,
        *,
        auth_provider: object | None = None,
        brain_root: Path | None = None,
    ) -> TestClient:
        root = FakeConversation(
            id="conv_root",
            title="Coordinator Session",
            external_session_id="agy-coord-1",
            reported_model="Orchestrator (Neon)",
            updated_at=1700000500.0,
        )
        child = FakeConversation(
            id="conv_child_1",
            title="QA:abcd1234abcd1234",
            root_conversation_id="conv_root",
            parent_conversation_id="conv_root",
            live_status="running",
            reported_model="Gemini 4 Neon",
            sub_agent_name="qa",
            task_summary="Run end-to-end tests",
            session_usage={"total_cost_usd": 0.42, "total_tokens": 1200},
            updated_at=1700000600.0,
        )
        store = FakeConversationStore(
            [root, child],
            owners={"conv_root": "alice"},
            accessible={"alice": {"conv_root"}},
            items_by_conv={
                "conv_child_1": [
                    {
                        "type": "function_call",
                        "data": {
                            "name": "run_command",
                            "arguments": json.dumps({"toolSummary": "pytest -q"}),
                        },
                    }
                ]
            },
        )
        router = APIRouter()
        routes.register_routes(router, auth_provider=auth_provider, conversation_store=store)
        app = FastAPI()
        app.include_router(router, prefix="/v1")
        return TestClient(app)

    def test_session_and_global_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            brain = fake_home / ".gemini" / "antigravity-cli" / "brain"
            sdir = brain / "agy-coord-1" / ".system_generated" / "swarm"
            sdir.mkdir(parents=True)
            (sdir / "members.json").write_text(
                json.dumps(
                    {
                        "title": "Demo Swarm",
                        "members": {"verifier": {"role": "worker", "killed": False}},
                    }
                ),
                encoding="utf-8",
            )
            (sdir / "board.jsonl").write_text(
                json.dumps({"seq": 1, "agent": "coordinator", "text": "@verifier check", "time": 1700000000})
                + "\n",
                encoding="utf-8",
            )

            with mock.patch.dict(
                os.environ,
                {"HOME": str(fake_home), "OMNIGENT_DATA_DIR": str(Path(tmp) / "om")},
                clear=False,
            ):
                client = self._build_store_and_client()
                resp = client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "conv_root"})
                self.assertEqual(resp.status_code, 200)
                data = resp.json()
                self.assertTrue(data["ok"])
                self.assertEqual(data["mode"], "both")
                self.assertEqual(data["native_swarm"]["title"], "Demo Swarm")
                self.assertEqual(data["subagent_tree"]["counts"]["working"], 1)
                self.assertEqual(data["subagent_tree"]["subagents"][0]["role"], "QA")

                g_resp = client.get("/v1/usage/swarm", params={"scope": "global"})
                self.assertEqual(g_resp.status_code, 200)
                g_data = g_resp.json()
                self.assertTrue(g_data["has_data"])
                self.assertEqual(g_data["sessions"][0]["mode"], "both")

                missing = client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "missing"})
                self.assertEqual(missing.status_code, 200)
                self.assertFalse(missing.json()["has_data"])

    def test_auth_enforcement(self) -> None:
        class DenyAuth:
            def __init__(self, user: str | None) -> None:
                self._user = user

            def get_user_id(self, request: object) -> str | None:
                return self._user

        bob_client = self._build_store_and_client(auth_provider=DenyAuth("bob"))
        forbidden = bob_client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "conv_root"})
        self.assertEqual(forbidden.status_code, 403)

    def test_widget_route_etag_and_js_syntax(self) -> None:
        client = self._build_store_and_client()
        res = client.get("/v1/usage/om-agy-swarm-panel.js")
        self.assertEqual(res.status_code, 200)
        self.assertIn("application/javascript", res.headers["content-type"])
        etag = res.headers["etag"]
        self.assertEqual(etag, widget.SWARM_WIDGET_ETAG)

        not_mod = client.get(
            "/v1/usage/om-agy-swarm-panel.js",
            headers={"If-None-Match": etag},
        )
        self.assertEqual(not_mod.status_code, 304)

        js = res.text
        self.assertNotIn("omnigent-omplugin-dock", js)
        self.assertNotIn(".swarm-backdrop", js)
        self.assertNotIn("swarmLayout", js)
        for token in (
            "window.__OM_PLUGIN_AGY_SWARM_PANEL__",
            "om-plugin-slot-agy-swarm-panel",
            "om-plugin-overlay-agy-swarm-panel",
            "omnigent:omplugin-swarm-tab-y",
            "omnigent:omplugin-swarm-drawer-width",
            "/v1/usage/swarm",
            "http://www.w3.org/2000/svg",
            "renderOrgChart",
            "renderOrgModal",
            "renderOrgChartQuickCard",
            "renderWorkflowDiagram",
            "renderProgressSummary",
            "wrapSvgText",
            ".swarm-tab",
            ".drawer-resize-handle",
            ".org-launch-card",
            ".org-modal-backdrop",
            ".org-modal",
            ".org-modal.fullscreen",
            'let swarmSubTab = "flow"',
        ):
            self.assertIn(token, js)
        self.assertNotIn("innerHTML", js)

        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as fh:
            fh.write(js)
            js_path = Path(fh.name)
        try:
            proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        finally:
            js_path.unlink(missing_ok=True)

    def test_widget_dom_smoke_org_workflow_wide_and_fallback(self) -> None:
        smoke_js = r"""
const assert = require("assert");
const vm = require("vm");

function makeElement(tag, ns) {
  const el = {
    tagName: tag,
    namespaceURI: ns || null,
    children: [],
    attributes: {},
    style: {},
    dataset: {},
    listeners: {},
    _className: "",
    _text: "",
    id: "",
    title: "",
    type: "",
    href: "",
    disabled: false,
    scrollTop: 0,
    scrollLeft: 0,
    shadowRoot: null,
    get className() { return this._className; },
    set className(v) { this._className = String(v || ""); },
    classList: null,
    setAttribute(k, v) {
      this.attributes[k] = String(v);
      if (k === "class") this._className = String(v);
    },
    getAttribute(k) { return this.attributes[k]; },
    addEventListener(evt, fn) {
      if (!this.listeners[evt]) this.listeners[evt] = [];
      this.listeners[evt].push(fn);
    },
    dispatchEvent(evt, payload) {
      const list = this.listeners[evt] || [];
      for (const fn of list) fn(payload || { stopPropagation() {}, preventDefault() {} });
    },
    append(...nodes) {
      for (const n of nodes) {
        if (n == null) continue;
        this.children.push(typeof n === "string" ? { nodeType: 3, textContent: n } : n);
      }
    },
    appendChild(n) { this.append(n); return n; },
    contains(n) { return this.children.includes(n); },
    attachShadow() {
      const sr = makeElement("#shadow");
      this.shadowRoot = sr;
      return sr;
    },
    getBoundingClientRect() { return { left: 10, top: 300, width: 520, height: 36, bottom: 336 }; },
    querySelector(sel) { return findOne(this, sel); },
    querySelectorAll(sel) { return findAll(this, sel); },
  };
  el.classList = {
    add(c) {
      const parts = new Set(el._className.split(/\s+/).filter(Boolean));
      parts.add(c);
      el._className = Array.from(parts).join(" ");
    },
    remove(c) {
      el._className = el._className.split(/\s+/).filter((x) => x && x !== c).join(" ");
    },
    toggle(c, force) {
      const has = this.contains(c);
      const next = force === undefined ? !has : Boolean(force);
      if (next) this.add(c); else this.remove(c);
      return next;
    },
    contains(c) { return el._className.split(/\s+/).filter(Boolean).includes(c); },
  };
  Object.defineProperty(el, "textContent", {
    get() {
      if (this.children.length === 0) return this._text;
      return this.children.map((c) => c.textContent || "").join("");
    },
    set(v) {
      this._text = String(v ?? "");
      this.children = [];
    },
  });
  return el;
}

function matchesSelector(el, sel) {
  if (!el || !el.tagName) return false;
  if (sel.startsWith(".")) {
    const classes = (el._className || "").split(/\s+/).filter(Boolean);
    return sel.slice(1).split(".").every((c) => classes.includes(c));
  }
  return el.tagName === sel;
}

function findAll(root, sel, out = []) {
  for (const c of root.children || []) {
    if (matchesSelector(c, sel)) out.push(c);
    if (c.shadowRoot) findAll(c.shadowRoot, sel, out);
    findAll(c, sel, out);
  }
  return out;
}

function findOne(root, sel) {
  return findAll(root, sel)[0] || null;
}

function findById(root, id) {
  if (!root) return null;
  if (root.id === id) return root;
  for (const c of root.children || []) {
    const hit = findById(c, id);
    if (hit) return hit;
  }
  return null;
}

const storage = new Map();
const body = makeElement("body");

let nextPayload = {
  ok: true,
  has_data: true,
  mode: "both",
  fetched_at: new Date().toISOString(),
  native_swarm: {
    title: "Test Swarm",
    board_total: 1,
    counts: { working: 1, waiting: 1, killed: 0 },
    board: [{ seq: 1, agent: "coordinator", text: "@frontend build", time: 1700000000 }],
    members: [{ name: "frontend", role: "worker", status: "working", task: "UI", activity: "Rendering", unread: 0, step_count: 3 }],
    threads: [{ id: "t1", title: "UI", goal: "Diagrams", tasks: ["frontend"] }],
  },
  subagent_tree: { counts: { total: 1, working: 1, waiting: 0, blocked: 0, done: 0, failed: 0 }, subagents: [] },
  org_chart: {
    root_id: "coordinator",
    nodes: [
      { id: "coordinator", parent_id: null, name: "Coordinator", subtitle: "Lead", kind: "coordinator", status: "working", completed_work: false, task: "Orchestrate parallel frontend and backend tasks across the swarm", activity: "Running", model: "Neon", unread: 0, step_count: 5, session_id: "sess-root" },
      { id: "frontend", parent_id: "coordinator", name: "frontend", subtitle: "worker", kind: "worker", status: "working", completed_work: false, task: "Build auto-fit SVG org chart with wrapped task lines", activity: "Editing SVG", model: "Neon", unread: 2, step_count: 2, session_id: "sess-fe" },
      { id: "backend", parent_id: "coordinator", name: "backend", subtitle: "worker", kind: "worker", status: "killed", completed_work: true, task: "Fix completed_work and unread flags in service", activity: "Done", model: "Neon", unread: 5, step_count: 4, session_id: "sess-be" },
      { id: "aborted", parent_id: "coordinator", name: "aborted", subtitle: "worker", kind: "worker", status: "killed", completed_work: false, task: "Cancelled exploratory task", activity: "Stopped", model: "Neon", unread: 4, step_count: 1, session_id: null },
    ],
    edges: [
      { from: "coordinator", to: "frontend", kind: "hierarchy" },
      { from: "coordinator", to: "backend", kind: "hierarchy" },
      { from: "coordinator", to: "aborted", kind: "hierarchy" },
      { from: "coordinator", to: "frontend", kind: "handoff", label: "brief", count: 1 },
      { from: "backend", to: "coordinator", kind: "[done]", label: "[done]", count: 1 },
    ],
  },
  workflow: {
    source: "steps",
    summary: { total: 2, done: 1, in_progress: 1, waiting: 0, blocked: 0, pending: 0, failed: 0, percent: 50, current_step_index: 2, current_step_title: "Render SVG" },
    steps: [
      { id: "s1", index: 1, title: "Plan API", detail: "Define schema", status: "done", parallel: false, owners: [{ name: "backend", status: "done", activity: "", session_id: null }] },
      { id: "s2", index: 2, title: "Render SVG", detail: "Org & Flow", status: "in_progress", parallel: true, owners: [{ name: "frontend", status: "working", activity: "Building chart", session_id: "sess-fe" }, { name: "verifier", status: "waiting", activity: "", session_id: null }] },
    ],
    handoffs: [{ seq: 1, from: "coordinator", to: "frontend", kind: "brief", snippet: "Add diagrams", time: 1700000010 }],
  },
};

const docListeners = {};
const winListeners = {};
const documentMock = {
  readyState: "complete",
  body,
  createElement: (tag) => makeElement(tag, null),
  createElementNS: (ns, tag) => makeElement(tag, ns),
  createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
  getElementById: (id) => findById(body, id),
  querySelector: () => null,
  addEventListener: (evt, fn) => {
    if (!docListeners[evt]) docListeners[evt] = [];
    docListeners[evt].push(fn);
  },
  dispatchEvent: (evt, payload) => {
    for (const fn of docListeners[evt] || []) fn(payload || {});
  },
  visibilityState: "visible",
};

const sandbox = {
  window: null,
  document: documentMock,
  navigator: { languages: ["en-US"], language: "en-US" },
  location: { pathname: "/c/sess-root", search: "" },
  history: { pushState: () => {}, replaceState: () => {} },
  localStorage: {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
  },
  requestAnimationFrame: (fn) => fn(),
  setInterval: () => 1,
  setTimeout,
  URLSearchParams,
  fetch: async () => ({ status: 200, json: async () => nextPayload }),
  innerWidth: 1280,
  innerHeight: 800,
  getComputedStyle: () => ({ display: "none", visibility: "hidden" }),
  console,
  Math, Date, Number, String, Boolean, Array, Map, Set, Object, JSON, Error,
};
sandbox.window = sandbox;
sandbox.window.addEventListener = (evt, fn) => {
  if (!winListeners[evt]) winListeners[evt] = [];
  winListeners[evt].push(fn);
};
sandbox.window.dispatchEvent = (evt, payload) => {
  for (const fn of winListeners[evt] || []) fn(payload || {});
};

(async () => {
  vm.runInNewContext(process.env.WIDGET_JS, sandbox);
  await new Promise((r) => setTimeout(r, 20));
  const dock = findById(body, "omnigent-omplugin-dock");
  assert.strictEqual(dock, null, "Swarm should NOT mount into bottom-left dock");
  const slot = findById(body, "om-plugin-slot-agy-swarm-panel");
  const overlay = findById(body, "om-plugin-overlay-agy-swarm-panel");
  assert(slot && overlay, "Hosts should be mounted directly on body");

  const tab = findOne(slot.shadowRoot, ".swarm-tab");
  assert(tab, "Right-edge Swarm tab should exist");
  assert(tab.textContent.includes("‹"), "Closed tab should show left chevron");

  // Vertical drag along right edge persists Y and ignores click
  tab.dispatchEvent("pointerdown", { button: 0, pointerId: 1, clientX: 1260, clientY: 300 });
  sandbox.window.dispatchEvent("pointermove", { pointerId: 1, clientX: 1260, clientY: 380 });
  sandbox.window.dispatchEvent("pointerup", { pointerId: 1, clientX: 1260, clientY: 380 });
  assert(storage.has("omnigent:omplugin-swarm-tab-y"), "Dragging tab should persist Y position");
  tab.dispatchEvent("click", { stopPropagation() {}, preventDefault() {} });
  const drawerPre = findOne(overlay.shadowRoot, ".drawer");
  assert(!drawerPre.classList.contains("open"), "Click immediately after drag should be ignored");

  // Normal click opens non-blocking right-side drawer (NO modal backdrop) defaulting to "flow"
  tab.dispatchEvent("click", { stopPropagation() {}, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 20));

  const drawer = findOne(overlay.shadowRoot, ".drawer");
  const blockingBackdrop = findOne(overlay.shadowRoot, ".swarm-backdrop");
  const orgBackdrop = findOne(overlay.shadowRoot, ".org-modal-backdrop");
  const orgModal = findOne(overlay.shadowRoot, ".org-modal");
  assert.strictEqual(blockingBackdrop, null, "Drawer must NOT have a blocking .swarm-backdrop");
  assert(drawer && drawer.classList.contains("open"), "Right drawer should open");
  assert(orgBackdrop && !orgBackdrop.classList.contains("open"), "Org modal backdrop should remain closed initially");
  assert(orgModal && !orgModal.classList.contains("open"), "Org modal should remain closed initially");
  assert(tab.textContent.includes("›"), "Open tab should show right chevron");

  // Default "flow" tab shows Workflow Flowchart + Org Chart quick-launch card, NOT wide inline SVG org chart
  const activeSeg = findAll(drawer, ".seg-btn").find((b) => b.classList.contains("active") && b.textContent === "Workflow");
  assert(activeSeg, "Default session sub-tab should be Workflow");
  assert(findOne(drawer, ".prog-wrap"), "Workflow progress summary should render");
  const launchCard = findOne(drawer, ".org-launch-card");
  assert(launchCard, "Org chart quick-launch card should render in Workflow tab");
  assert(launchCard.textContent.includes("Organization chart · 4 nodes"), "Quick-launch card should show node count");
  assert(drawer.textContent.includes("Workflow flowchart"), "Vertical Workflow Flowchart should render in Workflow tab");
  assert.strictEqual(findOne(drawer, ".org-viewport"), null, "Wide SVG org chart must NOT render inline inside narrow drawer");
  assert.strictEqual(findAll(drawer, ".org-node").length, 0, "Org nodes must NOT render inside narrow drawer");

  // Left-edge resize handle works within 380..760 and persists width
  const resizeHandle = findOne(drawer, ".drawer-resize-handle");
  assert(resizeHandle, "Drawer should render left-edge resize handle");
  resizeHandle.dispatchEvent("pointerdown", { button: 0, pointerId: 2, clientX: 840, stopPropagation() {}, preventDefault() {} });
  sandbox.window.dispatchEvent("pointermove", { pointerId: 2, clientX: 680 });
  sandbox.window.dispatchEvent("pointerup", { pointerId: 2, clientX: 680 });
  assert.strictEqual(storage.get("omnigent:omplugin-swarm-drawer-width"), "680");

  // Clicking Expand org chart button opens .org-modal + .org-modal-backdrop
  const expandBtn = findOne(launchCard, ".org-expand-btn");
  assert(expandBtn && expandBtn.textContent.includes("Expand org chart"), "Expand org chart button should exist");
  expandBtn.dispatchEvent("click");
  assert(orgBackdrop.classList.contains("open"), "Org modal backdrop should open");
  assert(orgModal.classList.contains("open"), "Org modal should open");
  assert(drawer.classList.contains("open"), "Right drawer should stay open behind org modal");
  const headerOrgBtn = findOne(drawer, ".org-header-btn");
  assert(headerOrgBtn && headerOrgBtn.classList.contains("active"), "Drawer header Org chart button should highlight active");

  // Org chart SVG checks inside .org-modal: auto-fit, arrowheads, 224x86 cards, tspans, completed_work, unread rules
  const orgSvg = findAll(findOne(orgModal, ".org-viewport"), "svg")[0];
  assert(orgSvg, "Org chart SVG should exist inside .org-modal");
  assert.strictEqual(orgSvg.namespaceURI, "http://www.w3.org/2000/svg");
  assert.strictEqual(orgSvg.style.width, "100%", "Auto-fit should size SVG width to 100%");
  assert.strictEqual(orgSvg.style.height, "auto", "Auto-fit should size SVG height to auto");
  assert.strictEqual(orgSvg.getAttribute("preserveAspectRatio"), "xMidYMid meet");
  assert(findAll(orgSvg, "marker").length >= 2, "Should include SVG arrowhead markers");

  const orgNodes = findAll(orgModal, ".org-node");
  assert.strictEqual(orgNodes.length, 4, "Should render 4 org nodes inside .org-modal");
  for (const nodeEl of orgNodes) {
    const bg = findOne(nodeEl, ".org-node-bg");
    assert.strictEqual(bg.getAttribute("width"), "224");
    assert.strictEqual(bg.getAttribute("height"), "86");
  }

  const feNode = orgNodes[1];
  const feTspans = findAll(feNode, "tspan");
  assert.strictEqual(feTspans.length, 2, "Frontend task should wrap into 2 <tspan> lines");
  assert(!feNode.textContent.includes("worker"), "Card should not show generic 'worker' subtitle");
  assert(feNode.textContent.includes("· 2 unread"), "Working node should show formatted unread count");

  const beNode = orgNodes[2];
  assert(beNode.textContent.includes("✓ Done"), "Completed killed worker should show Done");
  assert(!beNode.textContent.includes("Terminated"), "Completed killed worker should not show Terminated");
  assert(!beNode.textContent.includes("5 unread") && !beNode.textContent.includes("· 5"), "Killed worker must not show unread count");

  const abortedNode = orgNodes[3];
  assert(abortedNode.textContent.includes("Terminated"), "Incomplete killed worker should show Terminated");
  assert(!abortedNode.textContent.includes("4 unread") && !abortedNode.textContent.includes("· 4"), "Incomplete killed worker must not show unread count");

  // Manual zoom inside .org-modal switches out of auto-fit and enables pannable viewport
  const zoomInBtn = findAll(orgModal, ".btn-xs").find((b) => b.textContent === "+");
  assert(zoomInBtn, "Zoom in button should exist in org modal toolbar");
  zoomInBtn.dispatchEvent("click");
  const zoomedSvg = findAll(findOne(orgModal, ".org-viewport"), "svg")[0];
  assert(Number(zoomedSvg.getAttribute("width")) > 0, "Manual zoom should set numeric SVG width");
  assert(findOne(orgModal, ".org-viewport.pannable"), "Manual zoom should enable pannable viewport");
  const fitBtn = findAll(orgModal, ".btn-xs").find((b) => b.textContent === "Fit");
  fitBtn.dispatchEvent("click");
  assert(findOne(orgModal, ".org-viewport.autofit"), "Fit button should restore auto-fit mode");

  // Fullscreen toggle inside .org-modal
  const fullBtn = findAll(orgModal, ".btn-xs").find((b) => b.textContent.includes("Full"));
  assert(fullBtn, "Full toggle button should exist in org modal toolbar");
  fullBtn.dispatchEvent("click");
  assert(orgModal.classList.contains("fullscreen"), "Org modal should enter fullscreen mode");
  const exitFullBtn = findAll(orgModal, ".btn-xs").find((b) => b.textContent.includes("Exit full"));
  assert(exitFullBtn, "Exit full button should appear in fullscreen mode");
  exitFullBtn.dispatchEvent("click");
  assert(!orgModal.classList.contains("fullscreen"), "Clicking again should exit fullscreen mode");

  // Click node to inspect in .org-modal bottom inspector
  findAll(orgModal, ".org-node")[1].dispatchEvent("click");
  const inspector = findOne(orgModal, ".org-inspector");
  assert(inspector && inspector.textContent.includes("Build auto-fit SVG org chart"), "Inspector should display clicked node task");
  assert(inspector.textContent.includes("View session"), "Inspector should include session link");

  // Clicking org-modal backdrop closes ONLY org modal, leaving drawer open
  orgBackdrop.dispatchEvent("click");
  assert(!orgModal.classList.contains("open"), "Backdrop click should close org modal");
  assert(!orgBackdrop.classList.contains("open"), "Backdrop should hide");
  assert(drawer.classList.contains("open"), "Right drawer should remain open after closing org modal");

  // Re-open via drawer header button, then test 2-step Esc key priority
  findOne(drawer, ".org-header-btn").dispatchEvent("click");
  assert(orgModal.classList.contains("open"), "Header Org chart button should reopen org modal");
  documentMock.dispatchEvent("keydown", { key: "Escape" });
  assert(!orgModal.classList.contains("open"), "First Escape should close ONLY org modal");
  assert(drawer.classList.contains("open"), "Right drawer should remain open after first Escape");
  documentMock.dispatchEvent("keydown", { key: "Escape" });
  assert(!drawer.classList.contains("open"), "Second Escape should close the right drawer");

  // Re-open drawer and check Details / Board / fallback payload
  tab.dispatchEvent("click", { stopPropagation() {}, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 20));
  assert(drawer.classList.contains("open"), "Tab click should reopen right drawer");

  const detailsBtn = findAll(drawer, ".seg-btn").find((b) => b.textContent === "Details");
  assert(detailsBtn, "Details tab should exist");
  detailsBtn.dispatchEvent("click");
  assert(drawer.textContent.includes("UI"), "Details tab should show threads/members");

  const boardBtn = findAll(drawer, ".seg-btn").find((b) => b.textContent === "Board (1)");
  assert(boardBtn, "Board tab should exist");
  boardBtn.dispatchEvent("click");
  assert(drawer.textContent.includes("@frontend"), "Board tab should render board posts");

  const flowBtn = findAll(drawer, ".seg-btn").find((b) => b.textContent === "Workflow");
  assert(flowBtn, "Workflow tab should exist");
  flowBtn.dispatchEvent("click");

  // Fallback check on older payload missing org_chart & workflow
  nextPayload = { ok: true, has_data: true, mode: "swarm", native_swarm: { title: "Old", board_total: 0, counts: {}, members: [], threads: [] } };
  const refreshBtn = findAll(drawer, ".btn").find((b) => b.textContent === "Refresh");
  refreshBtn.dispatchEvent("click");
  await new Promise((r) => setTimeout(r, 20));
  assert(drawer.textContent.includes("Diagram data unavailable"), "Should degrade gracefully on missing diagram payload");
  assert.strictEqual(findOne(drawer, ".org-header-btn"), null, "Header org chart button should hide when org_chart has no nodes");
  console.log("SMOKE_OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        env = dict(os.environ, WIDGET_JS=widget.SWARM_WIDGET_JS)
        proc = subprocess.run(["node", "-e", smoke_js], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("SMOKE_OK", proc.stdout)


class InstallerAndCliTests(unittest.TestCase):
    def _prepare_temp_omnigent(self, tmp: Path) -> tuple[Path, Path, Path, str, str]:
        om_dir = tmp / "omnigent"
        (om_dir / "server" / "routes").mkdir(parents=True)
        usage_dst = om_dir / "server" / "routes" / "usage.py"
        app_dst = om_dir / "server" / "app.py"
        shutil.copyfile(ORIG_DIR / "usage.py.orig", usage_dst)
        shutil.copyfile(ORIG_DIR / "app.py.orig", app_dst)
        return (
            om_dir,
            usage_dst,
            app_dst,
            usage_dst.read_text(encoding="utf-8"),
            app_dst.read_text(encoding="utf-8"),
        )

    def test_install_idempotent_coexistence_and_exact_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            om_dir, usage_dst, app_dst, orig_usage, orig_app = self._prepare_temp_omnigent(Path(tmp))

            st0 = installer.status(om_dir)
            self.assertFalse(st0["installed"])

            res1 = installer.install(om_dir)
            self.assertTrue(res1["usage_py"]["changed"])
            self.assertTrue(res1["app_py"]["changed"])

            # Idempotent re-install
            res2 = installer.install(om_dir)
            self.assertFalse(res2["usage_py"]["changed"])
            self.assertFalse(res2["app_py"]["changed"])
            self.assertTrue(installer.status(om_dir)["installed"])

            patched_usage = usage_dst.read_text(encoding="utf-8")
            patched_app = app_dst.read_text(encoding="utf-8")
            compile(patched_usage, str(usage_dst), "exec")
            compile(patched_app, str(app_dst), "exec")

            # Execute create_usage_router from patched usage.py against a fake store
            spec = importlib.util.spec_from_file_location("patched_usage_test", usage_dst)
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            router = mod.create_usage_router(FakeConversationStore([]))
            route_paths = {getattr(r, "path", None) for r in router.routes}
            self.assertIn("/usage", route_paths)
            self.assertIn("/usage/swarm", route_paths)
            self.assertIn("/usage/om-agy-swarm-panel.js", route_paths)

            # Auto-detection fallback resolves installed omnigent dir
            auto_dir = installer.resolve_omnigent_dir()
            self.assertTrue((auto_dir / "server" / "app.py").is_file())

            # Test _rewrite_web_ui_index extracted from patched app.py
            ns: dict[str, object] = {"json": json, "re": __import__("re")}
            fn_start = patched_app.index("def _rewrite_web_ui_index(")
            fn_end = patched_app.index("\n\ndef ", fn_start)
            exec(patched_app[fn_start:fn_end], ns)
            rewritten = ns["_rewrite_web_ui_index"]("<html><head></head><body>ok</body></html>", "/proxy/6767")  # type: ignore[operator]
            self.assertIn('<script defer src="/proxy/6767/v1/usage/om-agy-swarm-panel.js"></script></body>', rewritten)

            # Simulate another plugin block alongside ours
            other_usage = (
                "    # --- om-plugin:other-plugin:start ---\n"
                "    pass\n"
                "    # --- om-plugin:other-plugin:end ---\n"
            )
            other_app = (
                "    # --- om-plugin:other-plugin:start ---\n"
                "    pass\n"
                "    # --- om-plugin:other-plugin:end ---\n"
            )
            usage_dst.write_text(
                patched_usage.replace("    return router", other_usage + "    return router"),
                encoding="utf-8",
            )
            app_dst.write_text(
                patched_app.replace("    return rewritten", other_app + "    return rewritten"),
                encoding="utf-8",
            )

            un_res = installer.uninstall(om_dir)
            self.assertTrue(un_res["usage_py"]["changed"])
            self.assertTrue(un_res["app_py"]["changed"])
            self.assertIn("# --- om-plugin:other-plugin:start ---", usage_dst.read_text(encoding="utf-8"))
            self.assertIn("# --- om-plugin:other-plugin:start ---", app_dst.read_text(encoding="utf-8"))
            self.assertNotIn(installer.START_MARKER, usage_dst.read_text(encoding="utf-8"))
            self.assertNotIn(installer.START_MARKER, app_dst.read_text(encoding="utf-8"))

            # Full clean install -> uninstall restores exact original bytes
            om_dir2, usage2, app2, orig_u2, orig_a2 = self._prepare_temp_omnigent(Path(tmp) / "clean")
            installer.install(om_dir2)
            installer.uninstall(om_dir2)
            self.assertEqual(usage2.read_text(encoding="utf-8"), orig_u2)
            self.assertEqual(app2.read_text(encoding="utf-8"), orig_a2)

    def test_cli_install_status_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            om_dir, usage_dst, app_dst, orig_usage, orig_app = self._prepare_temp_omnigent(Path(tmp))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.main(["status", "--omnigent-dir", str(om_dir)]), 0)
                self.assertEqual(cli.main(["install", "--omnigent-dir", str(om_dir)]), 0)
                self.assertTrue(installer.status(om_dir)["installed"])
                self.assertEqual(cli.main(["uninstall", "--omnigent-dir", str(om_dir)]), 0)
            self.assertEqual(usage_dst.read_text(encoding="utf-8"), orig_usage)
            self.assertEqual(app_dst.read_text(encoding="utf-8"), orig_app)
            self.assertIn('"installed": false', buf.getvalue())


class LanguageTests(unittest.TestCase):
    def test_widget_follows_browser_language(self) -> None:
        _assert_widget_i18n(self, widget.SWARM_WIDGET_JS)

    def test_backend_messages_follow_accept_language(self) -> None:
        self.assertTrue(service._accept_language_is_zh("zh-CN,zh;q=0.9,en;q=0.8"))
        self.assertTrue(service._accept_language_is_zh("zh-Hant-TW"))
        self.assertFalse(service._accept_language_is_zh("en-US,zh-CN;q=0.5"))
        self.assertFalse(service._accept_language_is_zh(None))
        self.assertEqual(service._tr("中文", "English"), "English")
        token = service._UI_LANG_ZH.set(True)
        try:
            self.assertEqual(service._tr("中文", "English"), "中文")
        finally:
            service._UI_LANG_ZH.reset(token)


if __name__ == "__main__":
    unittest.main()
