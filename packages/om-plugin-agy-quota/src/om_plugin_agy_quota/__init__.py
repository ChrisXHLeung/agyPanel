"""AGY 5-hour & weekly quota plugin for Omnigent."""

from __future__ import annotations

from .installer import install, status, uninstall
from .routes import register_routes
from .service import AgyQuotaService, parse_agy_quota_output, resolve_agy_bin
from .widget import QUOTA_WIDGET_JS, get_widget_js

__version__ = "0.1.0"

__all__ = [
    "AgyQuotaService",
    "QUOTA_WIDGET_JS",
    "__version__",
    "get_widget_js",
    "install",
    "parse_agy_quota_output",
    "register_routes",
    "resolve_agy_bin",
    "status",
    "uninstall",
]
