"""Composable install/uninstall/status patcher for Omnigent."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

PLUGIN_ID = "agy-swarm-panel"
START_MARKER = f"# --- om-plugin:{PLUGIN_ID}:start ---"
END_MARKER = f"# --- om-plugin:{PLUGIN_ID}:end ---"

_BLOCK_RE = re.compile(
    rf"^[ \t]*{re.escape(START_MARKER)}\r?\n.*?^[ \t]*{re.escape(END_MARKER)}\r?\n",
    re.MULTILINE | re.DOTALL,
)

_USAGE_BLOCK_LINES = [
    START_MARKER,
    "from om_plugin_agy_swarm_panel.routes import register_routes as _om_register_agy_swarm_panel",
    "_om_register_agy_swarm_panel(router, auth_provider=auth_provider, conversation_store=conversation_store)",
    END_MARKER,
]

_APP_BLOCK_LINES = [
    START_MARKER,
    '_om_script_agy_swarm_panel = f\'<script defer src="{base_path}/v1/usage/om-agy-swarm-panel.js"></script>\'',
    'if "</body>" in rewritten and _om_script_agy_swarm_panel not in rewritten:',
    '    rewritten = rewritten.replace("</body>", f"{_om_script_agy_swarm_panel}</body>", 1)',
    END_MARKER,
]


def resolve_omnigent_dir(omnigent_dir: str | Path | None = None) -> Path:
    """Resolve the target ``omnigent`` package directory."""
    if omnigent_dir is not None:
        target = Path(omnigent_dir).expanduser().resolve()
    else:
        import omnigent

        target = Path(omnigent.__file__).resolve().parent
    if not target.is_dir():
        raise FileNotFoundError(f"Omnigent directory does not exist: {target}")
    return target


def _target_paths(base_dir: Path) -> tuple[Path, Path]:
    return (
        base_dir / "server" / "routes" / "usage.py",
        base_dir / "server" / "app.py",
    )


def _has_block(text: str) -> bool:
    has_start = START_MARKER in text
    has_end = END_MARKER in text
    if has_start != has_end:
        raise RuntimeError(
            f"Incomplete plugin marker block ({START_MARKER} / {END_MARKER}); please inspect manually."
        )
    return has_start


def _insert_before_return(
    source: str,
    *,
    func_name: str,
    return_stmt: str,
    block_lines: list[str],
    file_label: str,
) -> tuple[str, bool]:
    if _has_block(source):
        return source, False

    func_match = re.search(rf"^def {re.escape(func_name)}\b", source, re.MULTILINE)
    if func_match is None:
        raise RuntimeError(f"Could not find function {func_name!r} in {file_label}")

    func_start = func_match.start()
    next_top = re.search(r"^(?:def |class |@)", source[func_match.end() :], re.MULTILINE)
    func_end = func_match.end() + next_top.start() if next_top is not None else len(source)

    body = source[func_start:func_end]
    ret_matches = list(
        re.finditer(rf"^([ \t]*){re.escape(return_stmt)}[ \t]*$", body, re.MULTILINE)
    )
    if not ret_matches:
        raise RuntimeError(
            f"Could not find {return_stmt!r} inside {func_name!r} in {file_label}"
        )

    last_ret = ret_matches[-1]
    indent = last_ret.group(1)
    newline = "\r\n" if "\r\n" in source else "\n"
    indented_block = newline.join(f"{indent}{line}" for line in block_lines) + newline

    insert_at = func_start + last_ret.start()
    updated = source[:insert_at] + indented_block + source[insert_at:]
    return updated, True


def _remove_block(source: str) -> tuple[str, bool]:
    if not _has_block(source):
        return source, False
    updated, count = _BLOCK_RE.subn("", source)
    if count == 0:
        raise RuntimeError("Found marker comments but failed to match marker block for removal.")
    return updated, True


def install(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Idempotently install plugin hooks into Omnigent's ``usage.py`` and ``app.py``."""
    base_dir = resolve_omnigent_dir(omnigent_dir)
    usage_path, app_path = _target_paths(base_dir)

    for p in (usage_path, app_path):
        if not p.is_file():
            raise FileNotFoundError(f"Expected Omnigent file not found: {p}")

    usage_orig = usage_path.read_text(encoding="utf-8")
    usage_new, usage_changed = _insert_before_return(
        usage_orig,
        func_name="create_usage_router",
        return_stmt="return router",
        block_lines=_USAGE_BLOCK_LINES,
        file_label=str(usage_path),
    )
    if usage_changed:
        usage_path.write_text(usage_new, encoding="utf-8")

    app_orig = app_path.read_text(encoding="utf-8")
    app_new, app_changed = _insert_before_return(
        app_orig,
        func_name="_rewrite_web_ui_index",
        return_stmt="return rewritten",
        block_lines=_APP_BLOCK_LINES,
        file_label=str(app_path),
    )
    if app_changed:
        app_path.write_text(app_new, encoding="utf-8")

    return {
        "plugin": PLUGIN_ID,
        "omnigent_dir": str(base_dir),
        "usage_py": {"path": str(usage_path), "changed": usage_changed, "installed": True},
        "app_py": {"path": str(app_path), "changed": app_changed, "installed": True},
    }


def uninstall(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Remove only this plugin's marker blocks from Omnigent's ``usage.py`` and ``app.py``."""
    base_dir = resolve_omnigent_dir(omnigent_dir)
    usage_path, app_path = _target_paths(base_dir)

    for p in (usage_path, app_path):
        if not p.is_file():
            raise FileNotFoundError(f"Expected Omnigent file not found: {p}")

    usage_orig = usage_path.read_text(encoding="utf-8")
    usage_new, usage_changed = _remove_block(usage_orig)
    if usage_changed:
        usage_path.write_text(usage_new, encoding="utf-8")

    app_orig = app_path.read_text(encoding="utf-8")
    app_new, app_changed = _remove_block(app_orig)
    if app_changed:
        app_path.write_text(app_new, encoding="utf-8")

    return {
        "plugin": PLUGIN_ID,
        "omnigent_dir": str(base_dir),
        "usage_py": {"path": str(usage_path), "changed": usage_changed, "installed": False},
        "app_py": {"path": str(app_path), "changed": app_changed, "installed": False},
    }


def status(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Report installation status for ``usage.py`` and ``app.py``."""
    base_dir = resolve_omnigent_dir(omnigent_dir)
    usage_path, app_path = _target_paths(base_dir)

    usage_installed = _has_block(usage_path.read_text(encoding="utf-8")) if usage_path.is_file() else False
    app_installed = _has_block(app_path.read_text(encoding="utf-8")) if app_path.is_file() else False

    return {
        "plugin": PLUGIN_ID,
        "omnigent_dir": str(base_dir),
        "installed": usage_installed and app_installed,
        "partially_installed": usage_installed != app_installed,
        "usage_py": {"path": str(usage_path), "exists": usage_path.is_file(), "installed": usage_installed},
        "app_py": {"path": str(app_path), "exists": app_path.is_file(), "installed": app_installed},
    }
