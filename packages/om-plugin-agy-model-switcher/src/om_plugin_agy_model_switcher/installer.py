"""Idempotent installer/uninstaller for om-plugin-agy-model-switcher."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

START_MARKER = "# --- om-plugin:agy-model-switcher:start ---"
END_MARKER = "# --- om-plugin:agy-model-switcher:end ---"

_USAGE_BLOCK = "\n".join(
    [
        f"    {START_MARKER}",
        "    from om_plugin_agy_model_switcher.routes import register_routes as _om_register_agy_model_switcher",
        "    _om_register_agy_model_switcher(router, auth_provider=auth_provider, conversation_store=conversation_store)",
        f"    {END_MARKER}",
    ]
)

_APP_BLOCK = "\n".join(
    [
        f"    {START_MARKER}",
        '    _om_script_agy_model_switcher = f\'<script defer src="{base_path}/v1/usage/om-agy-model-switcher.js"></script>\'',
        '    if "</body>" in rewritten and _om_script_agy_model_switcher not in rewritten:',
        '        rewritten = rewritten.replace("</body>", f"{_om_script_agy_model_switcher}</body>", 1)',
        f"    {END_MARKER}",
    ]
)

_REMOVE_BLOCK_RE = re.compile(
    rf"^[ \t]*{re.escape(START_MARKER)}\r?\n.*?^[ \t]*{re.escape(END_MARKER)}[ \t]*(?:\r?\n)?",
    re.MULTILINE | re.DOTALL,
)


def resolve_omnigent_dir(omnigent_dir: str | Path | None = None) -> Path:
    """Resolve the target ``omnigent`` package directory."""
    if omnigent_dir is not None:
        p = Path(omnigent_dir).expanduser().resolve()
        if (p / "server" / "routes" / "usage.py").is_file():
            return p
        if (p / "omnigent" / "server" / "routes" / "usage.py").is_file():
            return p / "omnigent"
        return p
    import omnigent

    return Path(omnigent.__file__).resolve().parent


def _target_paths(omnigent_dir: str | Path | None = None) -> tuple[Path, Path, Path]:
    base = resolve_omnigent_dir(omnigent_dir)
    usage_py = base / "server" / "routes" / "usage.py"
    app_py = base / "server" / "app.py"
    return base, usage_py, app_py


def _has_marker_block(text: str, file_path: Path) -> bool:
    has_start = START_MARKER in text
    has_end = END_MARKER in text
    if has_start and has_end:
        return True
    if has_start or has_end:
        raise RuntimeError(
            f"Incomplete om-plugin:agy-model-switcher marker block in {file_path}"
        )
    return False


def _insert_before_return_in_func(
    text: str,
    *,
    func_name: str,
    return_stmt: str,
    block: str,
    file_path: Path,
) -> tuple[str, bool]:
    if _has_marker_block(text, file_path):
        return text, False

    func_match = re.search(rf"^def {re.escape(func_name)}\b", text, re.MULTILINE)
    if func_match is None:
        raise RuntimeError(f"Could not locate `def {func_name}` in {file_path}")

    next_top = re.search(r"^(?:def |class |@)", text[func_match.end() :], re.MULTILINE)
    func_end = func_match.end() + next_top.start() if next_top is not None else len(text)
    func_body = text[func_match.start() : func_end]

    ret_match = re.search(rf"^([ \t]*){re.escape(return_stmt)}\b", func_body, re.MULTILINE)
    if ret_match is None:
        raise RuntimeError(
            f"Could not locate `{return_stmt}` inside `{func_name}` in {file_path}"
        )

    insert_at = func_match.start() + ret_match.start()
    newline = "\r\n" if "\r\n" in text else "\n"
    normalized_block = block.replace("\n", newline) + newline
    updated = text[:insert_at] + normalized_block + text[insert_at:]
    return updated, True


def _remove_block(text: str, file_path: Path) -> tuple[str, bool]:
    if not _has_marker_block(text, file_path):
        return text, False
    updated, count = _REMOVE_BLOCK_RE.subn("", text)
    return updated, count > 0


def install(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Install the model switcher route hook and web UI script tag into Omnigent."""
    base, usage_py, app_py = _target_paths(omnigent_dir)
    for path in (usage_py, app_py):
        if not path.is_file():
            raise FileNotFoundError(f"Expected Omnigent file not found: {path}")

    usage_text = usage_py.read_text(encoding="utf-8")
    new_usage, usage_changed = _insert_before_return_in_func(
        usage_text,
        func_name="create_usage_router",
        return_stmt="return router",
        block=_USAGE_BLOCK,
        file_path=usage_py,
    )

    app_text = app_py.read_text(encoding="utf-8")
    new_app, app_changed = _insert_before_return_in_func(
        app_text,
        func_name="_rewrite_web_ui_index",
        return_stmt="return rewritten",
        block=_APP_BLOCK,
        file_path=app_py,
    )

    if usage_changed:
        usage_py.write_text(new_usage, encoding="utf-8")
    if app_changed:
        app_py.write_text(new_app, encoding="utf-8")

    return {
        "omnigent_dir": str(base),
        "usage_py": str(usage_py),
        "app_py": str(app_py),
        "usage_changed": usage_changed,
        "app_changed": app_changed,
        "installed": True,
    }


def uninstall(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Remove only the agy-model-switcher marker blocks from Omnigent."""
    base, usage_py, app_py = _target_paths(omnigent_dir)
    for path in (usage_py, app_py):
        if not path.is_file():
            raise FileNotFoundError(f"Expected Omnigent file not found: {path}")

    usage_text = usage_py.read_text(encoding="utf-8")
    new_usage, usage_changed = _remove_block(usage_text, usage_py)

    app_text = app_py.read_text(encoding="utf-8")
    new_app, app_changed = _remove_block(app_text, app_py)

    if usage_changed:
        usage_py.write_text(new_usage, encoding="utf-8")
    if app_changed:
        app_py.write_text(new_app, encoding="utf-8")

    return {
        "omnigent_dir": str(base),
        "usage_py": str(usage_py),
        "app_py": str(app_py),
        "usage_changed": usage_changed,
        "app_changed": app_changed,
        "installed": False,
    }


def status(omnigent_dir: str | Path | None = None) -> dict[str, Any]:
    """Inspect installation state of om-plugin-agy-model-switcher."""
    base, usage_py, app_py = _target_paths(omnigent_dir)
    usage_exists = usage_py.is_file()
    app_exists = app_py.is_file()
    usage_installed = (
        _has_marker_block(usage_py.read_text(encoding="utf-8"), usage_py)
        if usage_exists
        else False
    )
    app_installed = (
        _has_marker_block(app_py.read_text(encoding="utf-8"), app_py)
        if app_exists
        else False
    )
    return {
        "omnigent_dir": str(base),
        "usage_py": str(usage_py),
        "app_py": str(app_py),
        "usage_exists": usage_exists,
        "app_exists": app_exists,
        "usage_installed": usage_installed,
        "app_installed": app_installed,
        "installed": usage_installed and app_installed,
    }
