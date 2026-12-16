from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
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

from agypanel import cli, installer, quota_service, routes, swarm_service, widget  # noqa: E402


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
ORIG_USAGE = ORIG_DIR / "usage.py.orig"
ORIG_APP = ORIG_DIR / "app.py.orig"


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

    def list_child_conversation_ids_by_parent(self, parent_ids: list[str]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {pid: [] for pid in parent_ids}
        for conv in self._convs.values():
            if conv.parent_conversation_id in out:
                out[conv.parent_conversation_id].append(conv.id)
        return out

    def list_items(self, cid: str, *, limit: int = 10, order: str = "desc") -> FakePage:
        items = list(self._items.get(cid, []))
        if order == "desc":
            items = list(reversed(items))
        return FakePage(data=items[:limit], has_more=False, last_id=None)


class UnifiedPanelPluginTests(unittest.TestCase):
    def test_no_hardcoded_user_home_in_src(self) -> None:
        for py_file in (SRC_ROOT / "agypanel").glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn("/home/chris", content, f"Hardcoded path in {py_file}")

    def _build_store_and_client(self, *, auth_provider: object | None = None) -> TestClient:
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

    def test_swarm_endpoints_and_auth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            brain = fake_home / ".gemini" / "antigravity-cli" / "brain"
            sdir = brain / "agy-coord-1" / ".system_generated" / "swarm"
            sdir.mkdir(parents=True)
            (sdir / "members.json").write_text(
                json.dumps({"title": "Demo Swarm", "members": {"verifier": {"role": "worker", "killed": False}}}),
                encoding="utf-8",
            )
            (sdir / "board.jsonl").write_text(
                json.dumps({"seq": 1, "agent": "coordinator", "text": "@verifier check", "time": 1700000000}) + "\n",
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

                g_resp = client.get("/v1/usage/swarm", params={"scope": "global"})
                self.assertEqual(g_resp.status_code, 200)
                self.assertTrue(g_resp.json()["has_data"])

                missing = client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "missing"})
                self.assertEqual(missing.status_code, 200)
                self.assertFalse(missing.json()["has_data"])

        class DenyAuth:
            def __init__(self, user: str | None) -> None:
                self._user = user

            def get_user_id(self, request: object) -> str | None:
                return self._user

        bob_client = self._build_store_and_client(auth_provider=DenyAuth("bob"))
        forbidden = bob_client.get("/v1/usage/swarm", params={"scope": "session", "session_id": "conv_root"})
        self.assertEqual(forbidden.status_code, 403)

    def test_widget_route_etag_i18n_and_js_syntax(self) -> None:
        client = self._build_store_and_client()
        res = client.get("/v1/usage/agypanel.js")
        self.assertEqual(res.status_code, 200)
        self.assertIn("application/javascript", res.headers["content-type"])
        etag = res.headers["etag"]
        self.assertEqual(etag, widget.PANEL_WIDGET_ETAG)

        not_mod = client.get("/v1/usage/agypanel.js", headers={"If-None-Match": etag})
        self.assertEqual(not_mod.status_code, 304)

        js = res.text
        _assert_widget_i18n(self, js)
        self.assertNotIn("omnigent-omplugin-dock", js)
        self.assertNotIn(".swarm-backdrop", js)
        self.assertNotIn("innerHTML", js)
        for token in (
            "window.__AGY_PANEL__",
            "agypanel-root",
            "omnigent:agypanel-tab-y",
            "omnigent:agypanel-drawer-width",
            "omnigent:agypanel-sections",
            "/v1/usage/swarm",
            "/v1/usage/quota",
            "/v1/usage/agy-models",
            "/v1/usage/agy-session",
            "http://www.w3.org/2000/svg",
            "renderBottomQuotaAndModelDock",
            "renderSessionModelCollapsible",
            "renderQuotaCollapsible",
            "createCollapsibleCard",
            "renderOrgChart",
            "renderOrgModal",
            "submitModelSwitch",
            ".drawer-bottom-dock",
            ".org-modal-backdrop",
            ".org-modal",
        ):
            self.assertIn(token, js)

        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as fh:
            fh.write(js)
            js_path = Path(fh.name)
        try:
            proc = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        finally:
            js_path.unlink(missing_ok=True)

    def test_unified_widget_dom_smoke(self) -> None:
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
    value: "",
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
const postedModels = [];

let nextSwarmPayload = {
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
      { id: "aborted", parent_id: "coordinator", name: "aborted", subtitle: "worker", kind: "worker", status: "killed", completed_work: false, task: "Cancelled exploratory task", activity: "Stopped", model: "Neon", unread: 4, step_count: 1, session_id: null, swarm_member: "aborted", has_transcript: true },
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
      { id: "s2", index: 2, title: "Render SVG", detail: "Org & Flow", status: "in_progress", parallel: true, owners: [{ name: "frontend", status: "working", activity: "Building chart", session_id: "sess-fe" }] },
    ],
    handoffs: [{ seq: 1, from: "coordinator", to: "frontend", kind: "brief", snippet: "Add diagrams", time: 1700000010 }],
  },
};

const quotaPayload = {
  ok: true,
  fetched_at: new Date().toISOString(),
  pools: [
    {
      id: "gemini",
      name: "Gemini 4 Neon",
      short_name: "Gemini",
      five_hour: { remaining_pct: 82, resets_in: "3h 10m" },
      weekly: { remaining_pct: 90, resets_in: "5d" },
    },
    {
      id: "claude",
      name: "Claude Opus 5.5",
      short_name: "Claude",
      five_hour: { remaining_pct: 55, resets_in: "2h 00m" },
      weekly: { remaining_pct: 70, resets_in: "4d" },
    },
  ],
};

const agyModelsPayload = {
  ok: true,
  models: [
    { id: "gemini-pro-orchestrator-neon", display_name: "Orchestrator (Neon)", group: "Gemini", recommended: true },
    { id: "gemini-4-neon-medium", display_name: "Gemini 4 Neon (Medium)", group: "Gemini", recommended: false },
    { id: "claude-opus-5-5-medium", display_name: "Claude Opus 5.5", group: "Claude", recommended: false },
  ],
};

const sessionInfoPayload = {
  ok: true,
  is_antigravity: true,
  live: true,
  busy: false,
  current_model: "Orchestrator (Neon)",
  current_model_id: "gemini-pro-orchestrator-neon",
  model_override: "gemini-pro-orchestrator-neon",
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
  fetch: async (url, opts) => {
    const u = String(url);
    if (u.includes("/v1/usage/quota")) return { status: 200, ok: true, json: async () => quotaPayload };
    if (u.includes("/v1/usage/agy-models")) return { status: 200, ok: true, json: async () => agyModelsPayload };
    if (u.includes("/v1/usage/agy-session/sess-root/model") && opts && opts.method === "POST") {
      const bodyObj = JSON.parse(opts.body);
      postedModels.push(bodyObj.model);
      sessionInfoPayload.current_model_id = bodyObj.model;
      sessionInfoPayload.current_model_display = "Claude Opus 5.5";
      return {
        status: 200,
        ok: true,
        json: async () => ({
          ok: true,
          mode: "live",
          model_id: bodyObj.model,
          display_name: "Claude Opus 5.5",
        }),
      };
    }
    if (u.includes("/v1/usage/agy-session/sess-root")) return { status: 200, ok: true, json: async () => sessionInfoPayload };
    if (u.includes("/v1/usage/swarm/transcript")) {
      return {
        status: 200,
        ok: true,
        json: async () => ({
          ok: true,
          session_id: "sess-root",
          member: { name: "aborted", status: "killed" },
          total_lines: 1,
          entries: [{ step_index: 7, type: "PLANNER_RESPONSE", model: "Neon", created_at: "2026-12-16T06:00:00Z", tools: ["read_board"], text: "Watched board updates" }],
        }),
      };
    }
    if (u.includes("/v1/usage/swarm")) return { status: 200, ok: true, json: async () => nextSwarmPayload };
    return { status: 404, ok: false, json: async () => ({ error: "not found" }) };
  },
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
  vm.runInNewContext(require("fs").readFileSync(process.env.WIDGET_JS_PATH, "utf8"), sandbox);
  await new Promise((r) => setTimeout(r, 30));

  // No bottom-left floating dock; single unified root
  assert.strictEqual(findById(body, "omnigent-omplugin-dock"), null, "No bottom-left dock should exist");
  const root = findById(body, "agypanel-root");
  assert(root && root.shadowRoot, "Unified #agypanel-root shadow host should exist");

  const tab = findOne(root.shadowRoot, ".swarm-tab");
  assert(tab && tab.textContent.includes("agyPanel"), "Right-edge agyPanel tab should exist");

  // Click opens non-blocking right drawer
  tab.dispatchEvent("click", { stopPropagation() {}, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 30));

  const drawer = findOne(root.shadowRoot, ".drawer");
  assert.strictEqual(findOne(root.shadowRoot, ".swarm-backdrop"), null, "Drawer must be non-blocking");
  assert(drawer && drawer.classList.contains("open"), "Right drawer should open");

  // Bottom dock renders inside right drawer with collapsible Quota & Model cards
  const bottomDock = findOne(drawer, ".drawer-bottom-dock");
  assert(bottomDock, "Bottom dock for Quota & Model must exist inside drawer");
  assert(bottomDock.textContent.includes("Quota & Model"), "Outer collapsible section header should appear");
  assert(bottomDock.textContent.includes("Session model"), "Session model card should render inside bottom dock");
  assert(bottomDock.textContent.includes("Remaining quota"), "Quota card should render inside bottom dock");
  assert(bottomDock.textContent.includes("82%"), "Quota bar value should render");

  // Collapse a module and verify persistence in omnigent:agypanel-sections
  const modCards = findAll(drawer, ".mod-card");
  assert(modCards.length >= 4, "All drawer sections should be collapsible .mod-card modules");
  const targetKey = modCards[0].getAttribute("data-section-key");
  assert(!modCards[0].classList.contains("collapsed"), "Module should start expanded");
  findOne(modCards[0], ".mod-head").dispatchEvent("click");
  const collapsedCard = findAll(drawer, ".mod-card").find((c) => c.getAttribute("data-section-key") === targetKey);
  assert(collapsedCard && collapsedCard.classList.contains("collapsed"), "Clicking .mod-head should collapse module");
  assert(storage.has("omnigent:agypanel-sections"), "Collapse state should persist in localStorage");
  findOne(collapsedCard, ".mod-head").dispatchEvent("click");
  const expandedCard = findAll(drawer, ".mod-card").find((c) => c.getAttribute("data-section-key") === targetKey);
  assert(expandedCard && !expandedCard.classList.contains("collapsed"), "Second click should expand module back");

  // Switch model from bottom dock dropdown + button
  const select = findOne(bottomDock, ".model-select");
  const applyBtn = findOne(bottomDock, ".btn.btn-primary");
  assert(select && applyBtn, "Model select & switch button must exist inside bottom dock");
  select.dispatchEvent("change", { target: { value: "claude-opus-5-5-medium" } });
  applyBtn.dispatchEvent("click", { stopPropagation() {}, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 30));
  assert.deepStrictEqual(postedModels, ["claude-opus-5-5-medium"], "Switching model should POST selected model");

  // Org chart expands into independent modal; 2-step Esc closes modal first then drawer
  const orgModal = findOne(root.shadowRoot, ".org-modal");
  const orgBackdrop = findOne(root.shadowRoot, ".org-modal-backdrop");
  const expandBtn = findOne(drawer, ".org-expand-btn");
  assert(expandBtn, "Expand org chart button should exist");
  expandBtn.dispatchEvent("click");
  assert(orgModal.classList.contains("open") && orgBackdrop.classList.contains("open"), "Org modal should pop out");
  assert.strictEqual(findAll(orgModal, ".org-node").length, 4, "4 org nodes should render inside .org-modal");
  const beNode = findAll(orgModal, ".org-node")[2];
  assert(beNode.textContent.includes("✓ Done"), "Completed killed worker shows Done");
  assert(!beNode.textContent.includes("5 unread"), "Killed worker omits unread");

  // Selecting native swarm worker without Omnigent session_id offers inline View log button
  const abortedNode = findAll(orgModal, ".org-node")[3];
  abortedNode.dispatchEvent("click");
  const logBtn = findOne(orgModal, ".org-log-btn");
  assert(logBtn && logBtn.textContent.includes("View log"), "Native worker without Omnigent session should offer View log");
  assert.strictEqual(findOne(orgModal, ".sub-link"), null, "Should not render broken View session link when session_id is null");
  logBtn.dispatchEvent("click");
  await new Promise((r) => setTimeout(r, 30));
  const transcriptBox = findOne(orgModal, ".org-transcript");
  assert(transcriptBox && transcriptBox.textContent.includes("Watched board updates"), "Clicking View log should render inline transcript steps");

  documentMock.dispatchEvent("keydown", { key: "Escape" });
  assert(!orgModal.classList.contains("open"), "First Escape closes org modal only");
  assert(drawer.classList.contains("open"), "Drawer remains open after first Escape");
  documentMock.dispatchEvent("keydown", { key: "Escape" });
  assert(!drawer.classList.contains("open"), "Second Escape closes drawer");

  // Reopen and verify single-agent Flowchart mode (mode: "single")
  tab.dispatchEvent("click", { stopPropagation() {}, preventDefault() {} });
  await new Promise((r) => setTimeout(r, 20));
  nextSwarmPayload = {
    ok: true,
    has_data: true,
    mode: "single",
    active_count: 0,
    total_count: 0,
    native_swarm: null,
    subagent_tree: null,
    org_chart: null,
    workflow: {
      source: "plan",
      summary: { total: 3, done: 1, skipped: 0, in_progress: 1, waiting: 0, blocked: 0, pending: 1, failed: 0, percent: 33, current_step_index: 2, current_step_title: "Implement feature" },
      steps: [
        { id: "step-1", index: 1, title: "Analyze codebase", detail: "Read routes and UI", status: "done", parallel: false, owners: [] },
        { id: "step-2", index: 2, title: "Implement feature", detail: "Add flowchart", status: "in_progress", parallel: false, owners: [{ name: "Gemini 4 Neon", status: "working", activity: "edit_file: widget.py", session_id: null }] },
        { id: "step-3", index: 3, title: "Run tests", detail: "Verify unit tests", status: "pending", parallel: false, owners: [] }
      ],
      handoffs: []
    }
  };
  const refreshBtnSingle = findAll(drawer, ".btn").find((b) => b.textContent === "Refresh");
  refreshBtnSingle.dispatchEvent("click");
  await new Promise((r) => setTimeout(r, 20));
  assert(findOne(drawer, ".prog-seg-bar"), "Segmented step progress bar should render");
  assert.strictEqual(findAll(drawer, ".prog-seg").length, 3, "Segmented bar should have 3 step segments");
  assert.strictEqual(findAll(drawer, ".wf-step").length, 3, "All 3 single-agent workflow step cards should render");
  assert.strictEqual(findOne(drawer, ".org-header-btn"), null, "Single-agent mode should hide Org chart button");
  assert(!drawer.textContent.includes("Details"), "Single-agent mode should omit multi-agent Details sub-tab");
  assert(tab.textContent.includes("1/3"), "Right-edge tab should show single-agent step progress badge 1/3");

  // Verify Workflow fallback on older incomplete swarm payload
  nextSwarmPayload = { ok: true, has_data: true, mode: "swarm", native_swarm: { title: "Old", board_total: 0, counts: {}, members: [], threads: [] } };
  const refreshBtn = findAll(drawer, ".btn").find((b) => b.textContent === "Refresh");
  refreshBtn.dispatchEvent("click");
  await new Promise((r) => setTimeout(r, 20));
  assert(drawer.textContent.includes("Diagram data unavailable"), "Missing diagram payload degrades cleanly");
  console.log("UNIFIED_SMOKE_OK");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as fh:
            fh.write(widget.PANEL_WIDGET_JS)
            js_path = Path(fh.name)
        try:
            env = dict(os.environ, WIDGET_JS_PATH=str(js_path))
            proc = subprocess.run(["node", "-e", smoke_js], env=env, capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            self.assertIn("UNIFIED_SMOKE_OK", proc.stdout)
        finally:
            js_path.unlink(missing_ok=True)


class InstallerAndCliTests(unittest.TestCase):
    def _make_temp_omnigent(self, root: Path) -> Path:
        omni_dir = root / "omnigent"
        (omni_dir / "server" / "routes").mkdir(parents=True)
        shutil.copy2(ORIG_USAGE, omni_dir / "server" / "routes" / "usage.py")
        shutil.copy2(ORIG_APP, omni_dir / "server" / "app.py")
        return omni_dir

    def test_install_idempotent_migration_of_all_legacy_plugins_and_uninstall(self) -> None:
        self.assertTrue(ORIG_USAGE.is_file(), f"Missing {ORIG_USAGE}")
        self.assertTrue(ORIG_APP.is_file(), f"Missing {ORIG_APP}")
        orig_usage_text = ORIG_USAGE.read_text(encoding="utf-8")
        orig_app_text = ORIG_APP.read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            omni_dir = self._make_temp_omnigent(Path(tmp))
            usage_path = omni_dir / "server" / "routes" / "usage.py"
            app_path = omni_dir / "server" / "app.py"

            # Pre-seed ALL FOUR legacy plugin blocks + sibling unrelated plugin block
            legacy_usage = "".join(
                f"    # --- om-plugin:{lid}:start ---\n    # old {lid}\n    # --- om-plugin:{lid}:end ---\n"
                for lid in ("agy", "agy-quota", "agy-model-switcher", "agy-swarm-panel", "other-plugin")
            )
            legacy_app = "".join(
                f"    # --- om-plugin:{lid}:start ---\n    # app {lid}\n    # --- om-plugin:{lid}:end ---\n"
                for lid in ("agy", "agy-quota", "agy-model-switcher", "agy-swarm-panel", "other-plugin")
            )
            usage_path.write_text(
                orig_usage_text.replace("    return router", legacy_usage + "    return router", 1),
                encoding="utf-8",
            )
            app_path.write_text(
                orig_app_text.replace("    return rewritten", legacy_app + "    return rewritten", 1),
                encoding="utf-8",
            )

            res1 = installer.install(omni_dir)
            self.assertTrue(res1["changed"])
            self.assertEqual(installer.status(omni_dir)["status"], "installed")

            patched_usage = usage_path.read_text(encoding="utf-8")
            patched_app = app_path.read_text(encoding="utf-8")
            compile(patched_usage, str(usage_path), "exec")
            compile(patched_app, str(app_path), "exec")

            for lid in ("agy", "agy-quota", "agy-model-switcher", "agy-swarm-panel"):
                self.assertNotIn(f"om-plugin:{lid}:", patched_usage)
                self.assertNotIn(f"om-plugin:{lid}:", patched_app)
            self.assertIn("om-plugin:other-plugin", patched_usage)
            self.assertIn("om-plugin:other-plugin", patched_app)
            self.assertIn('<script defer src="{base_path}/v1/usage/agypanel.js"></script>', patched_app)

            # Idempotent re-install
            res2 = installer.install(omni_dir)
            self.assertFalse(res2["changed"])
            self.assertEqual(usage_path.read_text(encoding="utf-8"), patched_usage)
            self.assertEqual(app_path.read_text(encoding="utf-8"), patched_app)

            # Execute create_usage_router from patched usage.py
            spec = importlib.util.spec_from_file_location("patched_usage_unified", usage_dst := usage_path)
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            router = mod.create_usage_router(FakeConversationStore([]))
            route_paths = {getattr(r, "path", None) for r in router.routes}
            for p in (
                "/usage/quota",
                "/usage/agy-models",
                "/usage/agy-session/{session_id}",
                "/usage/agy-session/{session_id}/model",
                "/usage/swarm",
                "/usage/agypanel.js",
            ):
                self.assertIn(p, route_paths)

            # Uninstall preserves other-plugin
            un1 = installer.uninstall(omni_dir)
            self.assertTrue(un1["changed"])
            self.assertEqual(installer.status(omni_dir)["status"], "not_installed")
            self.assertIn("om-plugin:other-plugin", usage_dst.read_text(encoding="utf-8"))
            self.assertIn("om-plugin:other-plugin", app_path.read_text(encoding="utf-8"))

            # Clean install -> uninstall restores exact original bytes
            clean_dir = self._make_temp_omnigent(Path(tmp) / "clean")
            installer.install(clean_dir)
            installer.uninstall(clean_dir)
            self.assertEqual((clean_dir / "server" / "routes" / "usage.py").read_text(encoding="utf-8"), orig_usage_text)
            self.assertEqual((clean_dir / "server" / "app.py").read_text(encoding="utf-8"), orig_app_text)

    def test_cli_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            omni_dir = self._make_temp_omnigent(Path(tmp))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.main(["status", "--omnigent-dir", str(omni_dir)]), 0)
                self.assertEqual(cli.main(["install", "--omnigent-dir", str(omni_dir)]), 0)
                self.assertEqual(installer.status(omni_dir)["status"], "installed")
                self.assertEqual(cli.main(["uninstall", "--omnigent-dir", str(omni_dir)]), 0)
            self.assertIn('"installed": false', buf.getvalue())


class LanguageTests(unittest.TestCase):
    def test_widget_follows_browser_language(self) -> None:
        _assert_widget_i18n(self, widget.PANEL_WIDGET_JS)

    def test_backend_messages_follow_accept_language(self) -> None:
        self.assertTrue(swarm_service._accept_language_is_zh("zh-CN,zh;q=0.9,en;q=0.8"))
        self.assertFalse(swarm_service._accept_language_is_zh("en-US,zh-CN;q=0.5"))
        self.assertEqual(swarm_service._tr("中文", "English"), "English")
        self.assertEqual(quota_service._tr("中文", "English"), "English")


if __name__ == "__main__":
    unittest.main()
