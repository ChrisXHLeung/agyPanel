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
        for token in (
            "window.__OM_PLUGIN_AGY_SWARM_PANEL__",
            "omnigent-omplugin-dock",
            "om-plugin-slot-agy-swarm-panel",
            "om-plugin-overlay-agy-swarm-panel",
            "omnigent:omplugin-dock-pos",
            'aside[aria-label="Conversations"]',
            "/v1/usage/swarm",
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
