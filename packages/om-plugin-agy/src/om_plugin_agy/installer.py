"""Idempotent marker-based installer/uninstaller for unified om-plugin-agy."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

PLUGIN_ID = "agy"
START_MARKER = f"# --- om-plugin:{PLUGIN_ID}:start ---"
END_MARKER = f"# --- om-plugin:{PLUGIN_ID}:end ---"

_USAGE_SNIPPET_LINES = (
    START_MARKER,
    "from om_plugin_agy.routes import register_routes as _om_register_agy",
    "_om_register_agy(router, auth_provider=auth_provider, conversation_store=conversation_store)",
    END_MARKER,
)

_APP_SNIPPET_LINES = (
    START_MARKER,
    '_om_script_agy = f\'<script defer src="{base_path}/v1/usage/om-agy-panel.js"></script>\'',
    'if "</body>" in rewritten and _om_script_agy not in rewritten:',
    '    rewritten = rewritten.replace("</body>", f"{_om_script_agy}</body>", 1)',
    END_MARKER,
)

_REMOVE_BLOCK_RE = re.compile(
    r"^[ \t]*"
    + re.escape(START_MARKER)
    + r"\r?\n.*?^[ \t]*"
    + re.escape(END_MARKER)
    + r"[ \t]*(?:\r?\n)?",
    re.MULTILINE | re.DOTALL,
)

_LEGACY_BLOCK_RES = tuple(
    re.compile(
        r"^[ \t]*"
        + re.escape(f"# --- om-plugin:{legacy_id}:start ---")
        + r"\r?\n.*?^[ \t]*"
        + re.escape(f"# --- om-plugin:{legacy_id}:end ---")
        + r"[ \t]*(?:\r?\n)?",
        re.MULTILINE | re.DOTALL,
    )
    for legacy_id in ("agy-quota", "agy-model-switcher", "agy-swarm-panel")
)


def detect_omnigent_dir() -> Path:
    """Locate the installed ``omnigent`` package directory."""
    try:
        import omnigent  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "Could not import 'omnigent' to auto-detect its directory; pass --omnigent-dir."
        ) from exc
    omnigent_file = getattr(omnigent, "__file__", None)
    if not omnigent_file:
        raise RuntimeError("Imported 'omnigent' has no __file__; pass --omnigent-dir.")
    return Path(omnigent_file).resolve().parent


def resolve_omnigent_dir(omnigent_dir: str | Path | None = None) -> Path:
    """Resolve and validate the target ``omnigent`` package directory."""
    base = Path(omnigent_dir).expanduser().resolve() if omnigent_dir is not None else detect_omnigent_dir()
    if (base / "server" / "routes" / "usage.py").is_file() and (base / "server" / "app.py").is_file():
        return base
    nested = base / "omnigent"
    if (nested / "server" / "routes" / "usage.py").is_file() and (nested / "server" / "app.py").is_file():
        return nested
    raise FileNotFoundError(
        f"Expected Omnigent files under {base} (missing server/routes/usage.py or server/app.py)"
    )


def _target_files(base: Path) -> tuple[Path, Path]:
    return base / "server" / "routes" / "usage.py", base / "server" / "app.py"


def _check_markers(text: str, path: Path) -> bool:
    has_start = START_MARKER in text
    has_end = END_MARKER in text
    if has_start != has_end:
        raise RuntimeError(f"Corrupted {PLUGIN_ID} marker block in {path}")
    return has_start


def _function_span(text: str, func_name: str, path: Path) -> tuple[int, int]:
    start_match = re.search(rf"^def {re.escape(func_name)}\b", text, re.MULTILINE)
    if not start_match:
        raise RuntimeError(f"Could not locate 'def {func_name}' in {path}")
    rest_start = start_match.end()
    next_top = re.search(r"^(?:def |class |@)", text[rest_start:], re.MULTILINE)
    end_idx = rest_start + next_top.start() if next_top else len(text)
    return start_match.start(), end_idx


def _remove_legacy_blocks(text: str) -> tuple[str, bool]:
    changed = False
    cur = text
    for pat in _LEGACY_BLOCK_RES:
        cur, count = pat.subn("", cur)
        if count > 0:
            changed = True
    return cur, changed


def _insert_before_return(
    text: str,
    *,
    func_name: str,
    return_expr: str,
    snippet_lines: tuple[str, ...],
    path: Path,
) -> tuple[str, bool]:
    cleaned_text, legacy_removed = _remove_legacy_blocks(text)
    if _check_markers(cleaned_text, path):
        return cleaned_text, legacy_removed

    fn_start, fn_end = _function_span(cleaned_text, func_name, path)
    fn_body = cleaned_text[fn_start:fn_end]
    newline = "\r\n" if "\r\n" in fn_body else "\n"

    matches = list(
        re.finditer(
            rf"^(?P<indent>[ \t]+)return {re.escape(return_expr)}\b",
            fn_body,
            re.MULTILINE,
        )
    )
    if not matches:
        raise RuntimeError(
            f"Could not locate 'return {return_expr}' inside '{func_name}' in {path}"
        )

    target = matches[-1]
    indent = target.group("indent")
    block = newline.join(f"{indent}{line}" for line in snippet_lines) + newline
    insert_at = fn_start + target.start()
    updated = cleaned_text[:insert_at] + block + cleaned_text[insert_at:]
    return updated, True


def _remove_block(text: str, path: Path) -> tuple[str, bool]:
    if not _check_markers(text, path):
        return text, False
    updated, count = _REMOVE_BLOCK_RE.subn("", text, count=1)
    if count != 1 or START_MARKER in updated or END_MARKER in updated:
        raise RuntimeError(f"Failed to cleanly remove {PLUGIN_ID} marker block in {path}")
    return updated, True


def install(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Install the unified ``om-plugin-agy`` hooks into Omnigent."""
    base = resolve_omnigent_dir(omnigent_dir)
    usage_path, app_path = _target_files(base)

    usage_text = usage_path.read_text(encoding="utf-8")
    new_usage, usage_changed = _insert_before_return(
        usage_text,
        func_name="create_usage_router",
        return_expr="router",
        snippet_lines=_USAGE_SNIPPET_LINES,
        path=usage_path,
    )
    if usage_changed:
        usage_path.write_text(new_usage, encoding="utf-8")

    app_text = app_path.read_text(encoding="utf-8")
    new_app, app_changed = _insert_before_return(
        app_text,
        func_name="_rewrite_web_ui_index",
        return_expr="rewritten",
        snippet_lines=_APP_SNIPPET_LINES,
        path=app_path,
    )
    if app_changed:
        app_path.write_text(new_app, encoding="utf-8")

    return {
        "plugin": PLUGIN_ID,
        "action": "install",
        "omnigent_dir": str(base),
        "usage_py_changed": usage_changed,
        "app_py_changed": app_changed,
        "changed": usage_changed or app_changed,
    }


def uninstall(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Remove only the ``om-plugin-agy`` hooks from Omnigent."""
    base = resolve_omnigent_dir(omnigent_dir)
    usage_path, app_path = _target_files(base)

    usage_text = usage_path.read_text(encoding="utf-8")
    new_usage, usage_changed = _remove_block(usage_text, usage_path)
    if usage_changed:
        usage_path.write_text(new_usage, encoding="utf-8")

    app_text = app_path.read_text(encoding="utf-8")
    new_app, app_changed = _remove_block(app_text, app_path)
    if app_changed:
        app_path.write_text(new_app, encoding="utf-8")

    return {
        "plugin": PLUGIN_ID,
        "action": "uninstall",
        "omnigent_dir": str(base),
        "usage_py_changed": usage_changed,
        "app_py_changed": app_changed,
        "changed": usage_changed or app_changed,
    }


def status(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Report installation status of ``om-plugin-agy`` in Omnigent."""
    base = resolve_omnigent_dir(omnigent_dir)
    usage_path, app_path = _target_files(base)

    usage_installed = _check_markers(usage_path.read_text(encoding="utf-8"), usage_path)
    app_installed = _check_markers(app_path.read_text(encoding="utf-8"), app_path)

    if usage_installed and app_installed:
        state = "installed"
    elif usage_installed or app_installed:
        state = "partial"
    else:
        state = "not_installed"

    return {
        "plugin": PLUGIN_ID,
        "omnigent_dir": str(base),
        "status": state,
        "installed": usage_installed and app_installed,
        "usage_py": usage_installed,
        "app_py": app_installed,
    }
