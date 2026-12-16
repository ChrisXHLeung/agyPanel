"""Unit, FastAPI TestClient, installer, i18n, and JS syntax tests for unified om-plugin-agy-quota."""

from __future__ import annotations

import asyncio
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
from unittest import mock

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PACKAGE_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from om_plugin_agy import routes, quota_service as service, widget  # noqa: E402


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
        self.user_id = user_id

    def get_user_id(self, request: object) -> str | None:
        _ = request
        return self.user_id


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
        _ = (limit, after)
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


class ParseQuotaAndModelsTests(unittest.TestCase):
    def test_parse_tsv_and_tty_formats(self) -> None:
        raw_tsv = (
            "Quota:\n"
            "Gemini Pro\tFive Hour\t95%\t2026-12-16 05:00 UTC\n"
            "Gemini Pro\tWeekly\t82%\t2026-12-20 00:00 UTC\n"
            "Claude / GPT\tFive Hour\t100%\t\n"
            "Claude / GPT\tWeekly\t64%\t2026-12-21 12:30 UTC\n"
        )
        pools = service.parse_agy_quota_output(raw_tsv)
        self.assertEqual([p["id"] for p in pools], ["gemini", "claude_gpt"])
        self.assertEqual(pools[0]["five_hour"], {"remaining_pct": 95, "reset_at": "2026-12-16T05:00:00Z"})
        self.assertEqual(pools[0]["weekly"], {"remaining_pct": 82, "reset_at": "2026-12-20T00:00:00Z"})
        self.assertEqual(pools[1]["five_hour"], {"remaining_pct": 100, "reset_at": None})
        self.assertEqual(pools[1]["weekly"], {"remaining_pct": 64, "reset_at": "2026-12-21T12:30:00Z"})

        raw_tty = (
            "Gemini 4   Five Hour   120%   2026-12-16 08:15 UTC\n"
            "Gemini 4   Weekly      7%\n"
            "Other Pool   Five Hour   50%   soon\n"
        )
        tty_pools = service.parse_agy_quota_output(raw_tty)
        self.assertEqual(tty_pools[0]["five_hour"]["remaining_pct"], 100)
        self.assertEqual(tty_pools[0]["weekly"], {"remaining_pct": 7, "reset_at": None})
        self.assertEqual(tty_pools[1]["id"], "other_pool")
        self.assertEqual(tty_pools[1]["five_hour"]["reset_at"], "soon")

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

    def test_no_hardcoded_home_paths_in_src(self) -> None:
        for py_file in (SRC_ROOT / "om_plugin_agy_quota").glob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn("/home/chris/", content, f"Hardcoded home path in {py_file}")

    def test_resolve_agy_bin_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_bin = Path(tmp) / "custom-agy"
            fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_bin.chmod(0o755)

            with mock.patch.dict(os.environ, {"OMNIGENT_AGY_BIN": str(fake_bin)}, clear=False):
                self.assertEqual(service.resolve_agy_bin(), str(fake_bin))

            with mock.patch.dict(os.environ, {"OMNIGENT_AGY_BIN": "/nonexistent/agy"}, clear=False):
                with mock.patch("om_plugin_agy.quota_service.shutil.which", return_value="/usr/local/bin/agy"):
                    self.assertEqual(service.resolve_agy_bin(), "/usr/local/bin/agy")

                with mock.patch("om_plugin_agy.quota_service.shutil.which", return_value=None):
                    expected = str(Path.home() / ".local" / "bin" / "agy")
                    self.assertEqual(service.resolve_agy_bin(), expected)


class AgyQuotaAndModelsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_service_cache_singleflight_and_stale_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            count_file = Path(tmp) / "count.txt"
            mode_file = Path(tmp) / "mode.txt"
            mode_file.write_text("ok", encoding="utf-8")
            script = Path(tmp) / "fake-agy"
            script.write_text(
                f"""#!/usr/bin/env python3
import pathlib, sys
cpath = pathlib.Path({str(count_file)!r})
n = int(cpath.read_text()) + 1 if cpath.exists() else 1
cpath.write_text(str(n))
mode = pathlib.Path({str(mode_file)!r}).read_text().strip()
if mode != "ok":
    sys.stderr.write("agy backend error\\n")
    sys.exit(2)
print("Gemini Pro\\tFive Hour\\t88%\\t2026-12-16 05:00 UTC")
print("Gemini Pro\\tWeekly\\t75%\\t2026-12-20 00:00 UTC")
""",
                encoding="utf-8",
            )
            script.chmod(0o755)

            svc = service.AgyQuotaService(
                cache_ttl_seconds=60.0,
                timeout_seconds=5,
                agy_bin=str(script),
            )
            res1, res2 = await asyncio.gather(svc.get_quota(), svc.get_quota())
            self.assertTrue(res1["ok"])
            self.assertTrue(res2["ok"])
            self.assertEqual(int(count_file.read_text()), 1)

            res_cached = await svc.get_quota()
            self.assertTrue(res_cached["cached"])
            self.assertFalse(res_cached["stale"])
            self.assertEqual(int(count_file.read_text()), 1)

            mode_file.write_text("fail", encoding="utf-8")
            res_stale = await svc.get_quota(refresh=True)
            self.assertTrue(res_stale["ok"])
            self.assertTrue(res_stale["cached"])
            self.assertTrue(res_stale["stale"])
            self.assertIn("agy backend error", res_stale["error"])

    async def test_service_cold_failure(self) -> None:
        svc = service.AgyQuotaService(agy_bin="/definitely/missing/agy-binary")
        res = await svc.get_quota()
        self.assertFalse(res["ok"])
        self.assertEqual(res["pools"], [])
        self.assertTrue(res["error"])

    async def test_models_service_caching_and_singleflight(self) -> None:
        svc = service.AgyModelsService(cache_ttl_seconds=60.0)
        calls = 0

        async def fake_run() -> list[dict[str, str]]:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return [{"id": "gemini-4-neon-medium", "display_name": "Gemini 4 Neon", "group": "Gemini"}]

        svc._run_agy_models = fake_run  # type: ignore[method-assign]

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


class RoutesTests(unittest.TestCase):
    def _build_client(
        self,
        *,
        user_id: str | None = "user-1",
        require_auth: bool = False,
        conversations: dict[str, SimpleNamespace] | None = None,
        owners: dict[str, str] | None = None,
        injector: object | None = None,
    ) -> tuple[TestClient, _FakeConversationStore, _FakeAuthProvider | None, list[bool]]:
        quota_calls: list[bool] = []

        class FakeQuotaService:
            async def get_quota(self, *, refresh: bool = False) -> dict[str, object]:
                quota_calls.append(refresh)
                return {
                    "ok": True,
                    "source": "agy",
                    "fetched_at": "2026-12-16T00:00:00Z",
                    "cache_ttl_seconds": 120.0,
                    "cached": False,
                    "stale": False,
                    "error": None,
                    "pools": [
                        {
                            "id": "gemini",
                            "name": "Gemini Pro",
                            "short_name": "Gemini",
                            "five_hour": {"remaining_pct": 92, "reset_at": "2026-12-16T05:00:00Z"},
                            "weekly": {"remaining_pct": 81, "reset_at": "2026-12-20T00:00:00Z"},
                        }
                    ],
                }

        models_svc = service.AgyModelsService(cache_ttl_seconds=600.0)

        async def fake_models() -> list[dict[str, str]]:
            return [
                {"id": "gemini-pro-orchestrator-neon", "display_name": "Orchestrator (Neon)", "group": "Orchestrator"},
                {"id": "claude-opus-5-5-medium", "display_name": "Claude Opus 5.5", "group": "Claude"},
            ]

        models_svc._run_agy_models = fake_models  # type: ignore[method-assign]

        app = FastAPI()
        router = APIRouter()
        store = _FakeConversationStore(conversations or {}, owners=owners)
        auth = _FakeAuthProvider(user_id) if require_auth else None
        routes.register_routes(
            router,
            auth_provider=auth,
            conversation_store=store,
            quota_service=FakeQuotaService(),  # type: ignore[arg-type]
            models_service=models_svc,
            model_injector=injector,  # type: ignore[arg-type]
        )
        app.include_router(router, prefix="/v1")
        return TestClient(app), store, auth, quota_calls

    def test_quota_models_and_widget_endpoints(self) -> None:
        client, _, auth, quota_calls = self._build_client(user_id=None, require_auth=True)
        self.assertEqual(client.get("/v1/usage/quota").status_code, 401)
        self.assertEqual(client.get("/v1/usage/agy-models").status_code, 401)

        assert auth is not None
        auth.user_id = "alice"
        ok_resp = client.get("/v1/usage/quota?refresh=1")
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.headers.get("cache-control"), "no-store")
        self.assertEqual(quota_calls, [True])
        self.assertEqual(ok_resp.json()["pools"][0]["id"], "gemini")

        m_resp = client.get("/v1/usage/agy-models")
        self.assertEqual(m_resp.status_code, 200)
        self.assertTrue(m_resp.json()["ok"])
        self.assertEqual(len(m_resp.json()["models"]), 2)

        js_resp = client.get("/v1/usage/om-agy-panel.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn("javascript", js_resp.headers["content-type"])
        self.assertEqual(js_resp.headers.get("x-content-type-options"), "nosniff")
        etag = js_resp.headers["etag"]

        not_mod = client.get("/v1/usage/om-agy-panel.js", headers={"If-None-Match": f"W/{etag}"})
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

        client, _, _, _ = self._build_client(
            user_id="user-1",
            require_auth=True,
            conversations=convs,
            owners={"s-agy": "user-1", "s-other": "user-1"},
            injector=fake_injector,
        )

        self.assertEqual(client.get("/v1/usage/agy-session/missing").status_code, 404)
        self.assertEqual(client.get("/v1/usage/agy-session/s-other").json()["is_antigravity"], False)

        asleep_state = {
            "bridge_id": "s-agy",
            "bridge_dir": Path("/tmp/fake-bridge"),
            "live": False,
            "busy": False,
            "pane_model_hint": None,
        }
        with mock.patch.object(service, "_inspect_agy_session_tmux", return_value=asleep_state):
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

        busy_state = {
            "bridge_id": "s-agy",
            "bridge_dir": Path("/tmp/fake-bridge"),
            "live": True,
            "busy": True,
            "pane_model_hint": None,
        }
        with mock.patch.object(service, "_inspect_agy_session_tmux", return_value=busy_state):
            sw_busy = client.post(
                "/v1/usage/agy-session/s-agy/model",
                json={"model": "gemini-pro-orchestrator-neon"},
            )
            self.assertEqual(sw_busy.status_code, 409)

        live_state = {
            "bridge_id": "s-agy",
            "bridge_dir": Path("/tmp/fake-bridge"),
            "live": True,
            "busy": False,
            "pane_model_hint": "Claude Opus 5.5",
        }
        with mock.patch.object(service, "_inspect_agy_session_tmux", return_value=live_state):
            sw_live = client.post(
                "/v1/usage/agy-session/s-agy/model",
                json={"model": "gemini-pro-orchestrator-neon"},
            )
            self.assertEqual(sw_live.status_code, 200)
            self.assertEqual(sw_live.json()["mode"], "live")
            self.assertEqual(injected, [(Path("/tmp/fake-bridge"), "gemini-pro-orchestrator-neon")])
            self.assertEqual(convs["s-agy"].reported_model, "Orchestrator (Neon)")

        self.assertEqual(
            client.post("/v1/usage/agy-session/s-agy/model", json={"model": "unknown-model"}).status_code,
            400,
        )
        self.assertEqual(
            client.post("/v1/usage/agy-session/s-agy/model", json={"model": "bad model"}).status_code,
            400,
        )

        url = "/v1/usage/agy-session/s-agy/model"
        self.assertEqual(
            client.post(url, json={"model": "unknown-model"}).json()["error"],
            "Unknown model ID: unknown-model",
        )
        self.assertEqual(
            client.post(url, json={"model": "unknown-model"}, headers={"Accept-Language": "en-US,en;q=0.9"}).json()["error"],
            "Unknown model ID: unknown-model",
        )
        self.assertEqual(
            client.post(url, json={"model": "unknown-model"}, headers={"Accept-Language": "zh-CN,zh;q=0.9"}).json()["error"],
            "未知的模型 ID: unknown-model",
        )


