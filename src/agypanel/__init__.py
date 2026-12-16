"""agyPanel — Unified Antigravity (AGY) plugin for Omnigent: Swarm/Subagents, Live Model Switcher, and Quota Monitor."""

from __future__ import annotations

from .installer import install, resolve_omnigent_dir, status, uninstall
from .quota_service import (
    AgyModelsService,
    AgyQuotaService,
    AgySessionBusyError,
    parse_agy_models_output,
    parse_agy_quota_output,
    resolve_agy_bin,
)
from .routes import register_routes
from .swarm_service import (
    build_org_chart,
    build_subagent_tree,
    build_workflow,
    extract_latest_update_steps,
    load_session_swarm_payload,
    parse_native_swarm_dir,
    parse_plan_markdown_steps,
)
from .widget import PANEL_WIDGET_JS, get_widget_js

__version__ = "0.5.0"

__all__ = [
    "AgyModelsService",
    "AgyQuotaService",
    "AgySessionBusyError",
    "PANEL_WIDGET_JS",
    "__version__",
    "build_org_chart",
    "build_subagent_tree",
    "build_workflow",
    "extract_latest_update_steps",
    "get_widget_js",
    "install",
    "load_session_swarm_payload",
    "parse_agy_models_output",
    "parse_agy_quota_output",
    "parse_native_swarm_dir",
    "parse_plan_markdown_steps",
    "register_routes",
    "resolve_agy_bin",
    "resolve_omnigent_dir",
    "status",
    "uninstall",
]
