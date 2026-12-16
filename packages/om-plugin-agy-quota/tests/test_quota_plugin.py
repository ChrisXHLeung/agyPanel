"""Unit, FastAPI TestClient, installer, and JS syntax tests for om-plugin-agy-quota."""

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
from unittest import mock

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PACKAGE_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from om_plugin_agy_quota import cli, installer, routes, service, widget  # noqa: E402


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


class ParseQuotaTests(unittest.TestCase):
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
                with mock.patch("om_plugin_agy_quota.service.shutil.which", return_value="/usr/local/bin/agy"):
                    self.assertEqual(service.resolve_agy_bin(), "/usr/local/bin/agy")

                with mock.patch("om_plugin_agy_quota.service.shutil.which", return_value=None):
                    expected = str(Path.home() / ".local" / "bin" / "agy")
                    self.assertEqual(service.resolve_agy_bin(), expected)


class AgyQuotaServiceTests(unittest.IsolatedAsyncioTestCase):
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


class RoutesTests(unittest.TestCase):
    def test_routes_and_auth_and_widget_etag(self) -> None:
        class FakeService:
            def __init__(self) -> None:
                self.calls: list[bool] = []

            async def get_quota(self, *, refresh: bool = False) -> dict[str, object]:
                self.calls.append(refresh)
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

        class FakeAuth:
            def __init__(self, user_id: str | None) -> None:
                self.user_id = user_id

            def get_user_id(self, request: object) -> str | None:
                _ = request
                return self.user_id

        fake_svc = FakeService()
        app = FastAPI()
        router = APIRouter()
        auth = FakeAuth(None)
        routes.register_routes(router, auth_provider=auth, service=fake_svc)  # type: ignore[arg-type]
        app.include_router(router, prefix="/v1")

        client = TestClient(app)
        unauth = client.get("/v1/usage/quota")
        self.assertEqual(unauth.status_code, 401)

        auth.user_id = "alice"
        ok_resp = client.get("/v1/usage/quota?refresh=1")
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.headers.get("cache-control"), "no-store")
        self.assertEqual(fake_svc.calls, [True])
        self.assertEqual(ok_resp.json()["pools"][0]["id"], "gemini")

        js_resp = client.get("/v1/usage/om-agy-quota.js")
        self.assertEqual(js_resp.status_code, 200)
        self.assertIn("javascript", js_resp.headers["content-type"])
        self.assertEqual(js_resp.headers.get("x-content-type-options"), "nosniff")
        etag = js_resp.headers["etag"]

        not_mod = client.get("/v1/usage/om-agy-quota.js", headers={"If-None-Match": etag})
        self.assertEqual(not_mod.status_code, 304)


class WidgetJsTests(unittest.TestCase):
    def test_js_syntax_and_shared_dock_contract(self) -> None:
        js = widget.get_widget_js()
        self.assertIn("window.__OM_PLUGIN_AGY_QUOTA__", js)
        self.assertIn("omnigent-omplugin-dock", js)
        self.assertIn("om-plugin-slot-agy-quota", js)
        self.assertIn("om-plugin-overlay-agy-quota", js)
        self.assertIn("omnigent:omplugin-dock-pos", js)
        self.assertIn("/v1/usage/quota", js)
        self.assertIn("attachShadow", js)
        self.assertNotIn("agy-models", js)
        self.assertNotIn("agy-session", js)
        self.assertNotIn("/v1/usage/swarm", js)

        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "node is required for JS syntax verification")
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as fh:
            fh.write(js)
            tmp_js = Path(fh.name)
        try:
            proc = subprocess.run(
                [node_bin, "--check", str(tmp_js)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        finally:
            tmp_js.unlink(missing_ok=True)


class InstallerTests(unittest.TestCase):
    def _make_temp_omnigent(self, root: Path) -> Path:
        omni_dir = root / "omnigent"
        (omni_dir / "server" / "routes").mkdir(parents=True)
        shutil.copy2(ORIG_USAGE, omni_dir / "server" / "routes" / "usage.py")
        shutil.copy2(ORIG_APP, omni_dir / "server" / "app.py")
        return omni_dir

    def test_install_idempotent_composability_and_uninstall(self) -> None:
        self.assertTrue(ORIG_USAGE.is_file(), f"Missing {ORIG_USAGE}")
        self.assertTrue(ORIG_APP.is_file(), f"Missing {ORIG_APP}")
        orig_usage_text = ORIG_USAGE.read_text(encoding="utf-8")
        orig_app_text = ORIG_APP.read_text(encoding="utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            omni_dir = self._make_temp_omnigent(Path(tmp))
            usage_path = omni_dir / "server" / "routes" / "usage.py"
            app_path = omni_dir / "server" / "app.py"

            st0 = installer.status(omni_dir)
            self.assertEqual(st0["status"], "not_installed")

            res1 = installer.install(omni_dir)
            self.assertTrue(res1["changed"])
            self.assertEqual(installer.status(omni_dir)["status"], "installed")

            patched_usage = usage_path.read_text(encoding="utf-8")
            patched_app = app_path.read_text(encoding="utf-8")
            compile(patched_usage, str(usage_path), "exec")
            compile(patched_app, str(app_path), "exec")

            self.assertIn(installer.START_MARKER, patched_usage)
            self.assertIn(
                "_om_register_agy_quota(router, auth_provider=auth_provider, conversation_store=conversation_store)",
                patched_usage,
            )
            self.assertIn('<script defer src="{base_path}/v1/usage/om-agy-quota.js"></script>', patched_app)

            # Verify _rewrite_web_ui_index injects the script tag cleanly.
            fn_start = patched_app.index("def _rewrite_web_ui_index(")
            fn_end = patched_app.index("\ndef _scope_with_base_path(", fn_start)
            ns: dict[str, object] = {"re": __import__("re"), "json": json}
            exec(patched_app[fn_start:fn_end], ns)
            rewritten = ns["_rewrite_web_ui_index"]("<html><head></head><body><div id='root'></div></body></html>", "/proxy/6767")  # type: ignore[operator]
            self.assertIn('<script defer src="/proxy/6767/v1/usage/om-agy-quota.js"></script></body>', rewritten)

            # Second install is an idempotent no-op.
            res2 = installer.install(omni_dir)
            self.assertFalse(res2["changed"])
            self.assertEqual(usage_path.read_text(encoding="utf-8"), patched_usage)
            self.assertEqual(app_path.read_text(encoding="utf-8"), patched_app)

            # Simulate a second plugin block right next to ours, then uninstall ours.
            other_usage_block = (
                "    # --- om-plugin:other-plugin:start ---\n"
                "    # keep me\n"
                "    # --- om-plugin:other-plugin:end ---\n"
            )
            other_app_block = (
                "    # --- om-plugin:other-plugin:start ---\n"
                "    # keep app me\n"
                "    # --- om-plugin:other-plugin:end ---\n"
            )
            usage_path.write_text(
                patched_usage.replace("    return router", other_usage_block + "    return router", 1),
                encoding="utf-8",
            )
            app_path.write_text(
                patched_app.replace("    return rewritten", other_app_block + "    return rewritten", 1),
                encoding="utf-8",
            )

            un1 = installer.uninstall(omni_dir)
            self.assertTrue(un1["changed"])
            self.assertEqual(installer.status(omni_dir)["status"], "not_installed")
            self.assertIn("# --- om-plugin:other-plugin:start ---", usage_path.read_text(encoding="utf-8"))
            self.assertIn("# --- om-plugin:other-plugin:start ---", app_path.read_text(encoding="utf-8"))

            # Clean round-trip back to exact original files.
            omni_clean = self._make_temp_omnigent(Path(tmp) / "clean")
            installer.install(omni_clean)
            installer.uninstall(omni_clean)
            self.assertEqual((omni_clean / "server" / "routes" / "usage.py").read_text(encoding="utf-8"), orig_usage_text)
            self.assertEqual((omni_clean / "server" / "app.py").read_text(encoding="utf-8"), orig_app_text)

            # Second uninstall is an idempotent no-op.
            un2 = installer.uninstall(omni_clean)
            self.assertFalse(un2["changed"])

    def test_cli_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            omni_dir = self._make_temp_omnigent(Path(tmp))
            self.assertEqual(cli.main(["status", "--omnigent-dir", str(omni_dir)]), 0)
            self.assertEqual(cli.main(["install", "--omnigent-dir", str(omni_dir)]), 0)
            self.assertEqual(installer.status(omni_dir)["status"], "installed")
            self.assertEqual(cli.main(["uninstall", "--omnigent-dir", str(omni_dir)]), 0)
            self.assertEqual(installer.status(omni_dir)["status"], "not_installed")


class LanguageTests(unittest.TestCase):
    def test_widget_follows_browser_language(self) -> None:
        _assert_widget_i18n(self, widget.QUOTA_WIDGET_JS)


if __name__ == "__main__":
    unittest.main()
