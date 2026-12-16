"""Tests for om-plugin-agy-model-switcher."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from om_plugin_agy_model_switcher import cli, installer, routes, service, widget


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


class _FakeAuthProvider:
    def __init__(self, user_id: str | None) -> None:
        self._user_id = user_id

    def get_user_id(self, request: object) -> str | None:
        return self._user_id


class _FakeConversationStore:
    def __init__(self, conversations: dict[str, SimpleNamespace], owners: dict[str, str] | None = None) -> None:
        self.conversations = conversations
        self.owners = owners or {}
        self.updates: list[tuple[str, dict[str, object]]] = []

    def get_conversation(self, session_id: str) -> SimpleNamespace | None:
        return self.conversations.get(session_id)

    def get_session_owner(self, root_id: str) -> str | None:
        return self.owners.get(root_id)

    def list_conversations(
        self,
        *,
        limit: int = 200,
        after: str | None = None,
        accessible_by: str | None = None,
    ) -> SimpleNamespace:
        accessible = [
            c
            for c in self.conversations.values()
            if accessible_by is None or self.owners.get(c.root_conversation_id or c.id) == accessible_by
        ]
        return SimpleNamespace(data=accessible, has_more=False, last_id=None)

    def update_conversation(self, session_id: str, **kwargs: object) -> None:
        conv = self.conversations[session_id]
        for k, v in kwargs.items():
            setattr(conv, k, v)
        self.updates.append((session_id, dict(kwargs)))


class ServiceTests(unittest.TestCase):
    def test_parse_agy_models_output(self) -> None:
        raw = (
            "\r\x1b[2KFetching available models...\n"
            "gemini-pro-orchestrator-neon   Orchestrator (Neon)\n"
            "gemini-4-neon-medium\tGemini 4 Neon (Medium)\n"
            "claude-opus-5-5-medium   Claude Opus 5.5\n"
            "gpt-5-codex   GPT-5 Codex\n"
            "custom-alpha   Custom Alpha\n"
            "gemini-4-neon-medium   Duplicate Should Skip\n"
            "bad id with spaces   Ignored\n"
        )
        parsed = service.parse_agy_models_output(raw)
        self.assertEqual(
            [m["id"] for m in parsed],
            [
                "gemini-pro-orchestrator-neon",
                "gemini-4-neon-medium",
                "claude-opus-5-5-medium",
                "gpt-5-codex",
                "custom-alpha",
            ],
        )
        self.assertEqual(
            [m["group"] for m in parsed],
            ["Orchestrator", "Gemini", "Claude", "GPT", "Other"],
        )

    def test_resolve_agy_bin_precedence_and_no_hardcoded_home(self) -> None:
        src_dir = Path(__file__).resolve().parents[1] / "src"
        for py_file in src_dir.rglob("*.py"):
            self.assertNotIn("/home/chris/", py_file.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "custom-agy"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            with patch.dict(os.environ, {"OMNIGENT_AGY_BIN": str(fake_bin)}, clear=False):
                self.assertEqual(service._resolve_agy_bin(), str(fake_bin))

        with patch.dict(os.environ, {}, clear=True):
            with patch("om_plugin_agy_model_switcher.service.shutil.which", return_value="/usr/local/bin/agy"):
                self.assertEqual(service._resolve_agy_bin(), "/usr/local/bin/agy")
            with patch("om_plugin_agy_model_switcher.service.shutil.which", return_value=None):
                self.assertEqual(
                    service._resolve_agy_bin(),
                    str(Path.home() / ".local" / "bin" / "agy"),
                )

    def test_pane_busy_and_model_hint(self) -> None:
        self.assertTrue(service._is_pane_busy("Running... esc to cancel"))
        self.assertTrue(service._is_pane_busy("Do you trust the contents of this folder?"))
        self.assertTrue(service._is_pane_busy("↑/↓ Navigate · enter Select"))
        self.assertFalse(service._is_pane_busy("> ready\n? for shortcuts   Gemini 4 Neon · medium"))

        self.assertEqual(
            service._extract_pane_model_hint("Model set to Claude Opus 5.5\n> "),
            "Claude Opus 5.5",
        )
        self.assertEqual(
            service._extract_pane_model_hint("? for shortcuts   Orchestrator · Gemini 4 Neon · high"),
            "Gemini 4 Neon (High)",
        )

    def test_models_service_caching_and_singleflight(self) -> None:
        svc = service.AgyModelsService(cache_ttl_seconds=60.0)
        calls = 0

        async def fake_run() -> list[dict[str, str]]:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return [{"id": "gemini-4-neon-medium", "display_name": "Gemini 4 Neon", "group": "Gemini"}]

        svc._run_agy_models = fake_run  # type: ignore[method-assign]

        async def scenario() -> None:
            r1, r2 = await asyncio.gather(svc.get_models(), svc.get_models())
            self.assertEqual(calls, 1)
            self.assertTrue(r1["ok"])
            self.assertFalse(r1["cached"])
            self.assertTrue(r2["ok"])

            r3 = await svc.get_models()
            self.assertEqual(calls, 1)
            self.assertTrue(r3["cached"])
            self.assertFalse(r3["stale"])

            r4 = await svc.get_models(refresh=True)
            self.assertEqual(calls, 2)
            self.assertFalse(r4["cached"])

        asyncio.run(scenario())


class RoutesTests(unittest.TestCase):
    def _build_client(
        self,
        *,
        user_id: str | None = "user-1",
        require_auth: bool = False,
        conversations: dict[str, SimpleNamespace] | None = None,
        owners: dict[str, str] | None = None,
        injector: object | None = None,
    ) -> tuple[TestClient, _FakeConversationStore]:
        app = FastAPI()
        router = APIRouter()
        store = _FakeConversationStore(conversations or {}, owners=owners)
        auth = _FakeAuthProvider(user_id) if require_auth else None

        svc = service.AgyModelsService(cache_ttl_seconds=600.0)

        async def fake_run() -> list[dict[str, str]]:
            return [
                {"id": "gemini-pro-orchestrator-neon", "display_name": "Orchestrator (Neon)", "group": "Orchestrator"},
                {"id": "claude-opus-5-5-medium", "display_name": "Claude Opus 5.5", "group": "Claude"},
            ]

        svc._run_agy_models = fake_run  # type: ignore[method-assign]
        routes.register_routes(
            router,
            auth_provider=auth,
            conversation_store=store,
            models_service=svc,
            model_injector=injector,  # type: ignore[arg-type]
        )
        app.include_router(router, prefix="/v1")
        return TestClient(app), store

    def test_models_and_widget_endpoints(self) -> None:
        client, _ = self._build_client()
        resp = client.get("/v1/usage/agy-models")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(len(body["models"]), 2)

        js_resp = client.get("/v1/usage/om-agy-model-switcher.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn("application/javascript", js_resp.headers["content-type"])
        self.assertEqual(js_resp.headers["x-content-type-options"], "nosniff")
        etag = js_resp.headers["etag"]

        not_mod = client.get("/v1/usage/om-agy-model-switcher.js", headers={"If-None-Match": f"W/{etag}"})
        self.assertEqual(not_mod.status_code, 304)

    def test_session_inspect_and_switch_live_busy_asleep(self) -> None:
        convs = {
            "s-agy": SimpleNamespace(
                id="s-agy",
                root_conversation_id="s-agy",
                labels={"omnigent.wrapper": "antigravity-native-ui"},
                harness_override=None,
                model_override="gemini-pro-orchestrator-neon",
                reported_model=None,
            ),
            "s-other": SimpleNamespace(
                id="s-other",
                root_conversation_id="s-other",
                labels={"omnigent.wrapper": "claude-code-native-ui"},
                harness_override=None,
                model_override=None,
                reported_model=None,
            ),
        }
        injected: list[tuple[Path, str]] = []

        def fake_injector(bridge_dir: Path, model_id: str) -> None:
            injected.append((bridge_dir, model_id))

        client, store = self._build_client(
            user_id="user-1",
            require_auth=True,
            conversations=convs,
            owners={"s-agy": "user-1", "s-other": "user-1"},
            injector=fake_injector,
        )

        self.assertEqual(client.get("/v1/usage/agy-session/missing").status_code, 404)
        self.assertEqual(client.get("/v1/usage/agy-session/s-other").json()["is_antigravity"], False)

        # Asleep session inspection and switch
        asleep_state = {
            "bridge_id": "s-agy",
            "bridge_dir": Path("/tmp/fake-bridge"),
            "live": False,
            "busy": False,
            "pane_model_hint": None,
        }
        with patch.object(service, "_inspect_agy_session_tmux", return_value=asleep_state):
            info = client.get("/v1/usage/agy-session/s-agy")
            self.assertEqual(info.status_code, 200)
            self.assertEqual(info.json()["current_model_id"], "gemini-pro-orchestrator-neon")

            sw_asleep = client.post(
                "/v1/usage/agy-session/s-agy/model",
                json={"model": "claude-opus-5-5-medium"},
            )
            self.assertEqual(sw_asleep.status_code, 200)
            self.assertEqual(sw_asleep.json()["mode"], "saved_for_next_launch")
            self.assertEqual(convs["s-agy"].model_override, "claude-opus-5-5-medium")
            self.assertEqual(injected, [])

        # Live busy -> 409
        busy_state = {
            "bridge_id": "s-agy",
            "bridge_dir": Path("/tmp/fake-bridge"),
            "live": True,
            "busy": True,
            "pane_model_hint": None,
        }
        with patch.object(service, "_inspect_agy_session_tmux", return_value=busy_state):
            sw_busy = client.post(
                "/v1/usage/agy-session/s-agy/model",
                json={"model": "gemini-pro-orchestrator-neon"},
            )
            self.assertEqual(sw_busy.status_code, 409)

        # Live idle -> 200 + injector called
        live_state = {
            "bridge_id": "s-agy",
            "bridge_dir": Path("/tmp/fake-bridge"),
            "live": True,
            "busy": False,
            "pane_model_hint": "Claude Opus 5.5",
        }
        with patch.object(service, "_inspect_agy_session_tmux", return_value=live_state):
            sw_live = client.post(
                "/v1/usage/agy-session/s-agy/model",
                json={"model": "gemini-pro-orchestrator-neon"},
            )
            self.assertEqual(sw_live.status_code, 200)
            self.assertEqual(sw_live.json()["mode"], "live")
            self.assertEqual(injected, [(Path("/tmp/fake-bridge"), "gemini-pro-orchestrator-neon")])
            self.assertEqual(convs["s-agy"].reported_model, "Orchestrator (Neon)")

        # Invalid model -> 400
        self.assertEqual(
            client.post("/v1/usage/agy-session/s-agy/model", json={"model": "unknown-model"}).status_code,
            400,
        )
        self.assertEqual(
            client.post("/v1/usage/agy-session/s-agy/model", json={"model": "bad model"}).status_code,
            400,
        )

        # Error messages follow the browser's Accept-Language (English unless zh*)
        url = "/v1/usage/agy-session/s-agy/model"
        default_err = client.post(url, json={"model": "unknown-model"}).json()["error"]
        self.assertEqual(default_err, "Unknown model ID: unknown-model")
        en_err = client.post(url, json={"model": "unknown-model"}, headers={"Accept-Language": "en-US,en;q=0.9"}).json()["error"]
        self.assertEqual(en_err, "Unknown model ID: unknown-model")
        zh_err = client.post(url, json={"model": "unknown-model"}, headers={"Accept-Language": "zh-CN,zh;q=0.9"}).json()["error"]
        self.assertEqual(zh_err, "未知的模型 ID: unknown-model")


class WidgetAndInstallerTests(unittest.TestCase):
    def test_widget_js_syntax_and_contract_ids(self) -> None:
        js = widget.MODEL_SWITCHER_WIDGET_JS
        for token in (
            "window.__OM_PLUGIN_AGY_MODEL_SWITCHER__",
            "omnigent-omplugin-dock",
            "om-plugin-slot-agy-model-switcher",
            "om-plugin-overlay-agy-model-switcher",
            "omnigent:omplugin-dock-pos",
            "/v1/usage/agy-models",
            "/v1/usage/agy-session",
        ):
            self.assertIn(token, js)

        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write(js)
            js_path = fh.name
        try:
            proc = subprocess.run(
                ["node", "--check", js_path],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        finally:
            Path(js_path).unlink(missing_ok=True)

    def test_installer_idempotent_composable_and_clean_uninstall(self) -> None:
        if not ORIG_USAGE.is_file() or not ORIG_APP.is_file():
            self.skipTest("Reference orig-0.26.0 files not present")

        orig_usage_text = ORIG_USAGE.read_text(encoding="utf-8")
        orig_app_text = ORIG_APP.read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "omnigent"
            usage_py = root / "server" / "routes" / "usage.py"
            app_py = root / "server" / "app.py"
            usage_py.parent.mkdir(parents=True, exist_ok=True)
            usage_py.write_text(orig_usage_text, encoding="utf-8")
            app_py.write_text(orig_app_text, encoding="utf-8")

            st0 = installer.status(root)
            self.assertFalse(st0["installed"])

            res1 = installer.install(root)
            self.assertTrue(res1["usage_changed"])
            self.assertTrue(res1["app_changed"])
            self.assertTrue(installer.status(root)["installed"])

            # Verify _rewrite_web_ui_index injects the deferred script tag cleanly
            app_ns: dict[str, object] = {"re": __import__("re"), "json": json}
            func_src = app_py.read_text(encoding="utf-8")
            start = func_src.index("def _rewrite_web_ui_index(")
            end = func_src.index("def _scope_with_base_path(")
            exec(func_src[start:end], app_ns)
            rewritten = app_ns["_rewrite_web_ui_index"](  # type: ignore[operator]
                "<html><head></head><body><div id='root'></div></body></html>",
                "/proxy/6767",
            )
            self.assertIn(
                '<script defer src="/proxy/6767/v1/usage/om-agy-model-switcher.js"></script></body>',
                rewritten,
            )

            # Second install must be an idempotent no-op
            res2 = installer.install(root)
            self.assertFalse(res2["usage_changed"])
            self.assertFalse(res2["app_changed"])

            # Uninstall must restore byte-for-byte original content
            unres = installer.uninstall(root)
            self.assertTrue(unres["usage_changed"])
            self.assertTrue(unres["app_changed"])
            self.assertEqual(usage_py.read_text(encoding="utf-8"), orig_usage_text)
            self.assertEqual(app_py.read_text(encoding="utf-8"), orig_app_text)

            # Composability with sibling plugins: uninstalling only removes our block
            quota_u = (
                "    # --- om-plugin:agy-quota:start ---\n"
                "    pass\n"
                "    # --- om-plugin:agy-quota:end ---\n"
            )
            swarm_u = (
                "    # --- om-plugin:agy-swarm-panel:start ---\n"
                "    pass\n"
                "    # --- om-plugin:agy-swarm-panel:end ---\n"
            )
            usage_py.write_text(
                orig_usage_text.replace("    return router", f"{quota_u}    return router", 1),
                encoding="utf-8",
            )
            installer.install(root)
            usage_py.write_text(
                usage_py.read_text(encoding="utf-8").replace(
                    "    return router", f"{swarm_u}    return router", 1
                ),
                encoding="utf-8",
            )
            installer.uninstall(root)
            final_usage = usage_py.read_text(encoding="utf-8")
            self.assertIn("om-plugin:agy-quota:start", final_usage)
            self.assertIn("om-plugin:agy-swarm-panel:start", final_usage)
            self.assertNotIn("om-plugin:agy-model-switcher", final_usage)

            # Auto-detect check (read-only)
            detected = installer.resolve_omnigent_dir(None)
            self.assertTrue((detected / "server" / "app.py").is_file())

            # CLI smoke test
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.main(["install", "--omnigent-dir", str(root)]), 0)
                buf.truncate(0)
                buf.seek(0)
                self.assertEqual(cli.main(["status", "--omnigent-dir", str(root), "--json"]), 0)
                status_payload = json.loads(buf.getvalue())
                self.assertTrue(status_payload["installed"])
                self.assertEqual(cli.main(["uninstall", "--omnigent-dir", str(root)]), 0)
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                self.assertEqual(cli.main(["install", "--omnigent-dir", str(root / "missing")]), 1)


class LanguageTests(unittest.TestCase):
    def test_widget_follows_browser_language(self) -> None:
        _assert_widget_i18n(self, widget.MODEL_SWITCHER_WIDGET_JS)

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
