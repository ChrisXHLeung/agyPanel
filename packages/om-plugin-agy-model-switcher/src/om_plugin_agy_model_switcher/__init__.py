"""Standalone Omnigent plugin for Antigravity session model switching."""

from __future__ import annotations

from .installer import install, resolve_omnigent_dir, status, uninstall
from .routes import register_routes
from .service import (
    AgyModelsService,
    AgySessionBusyError,
    inject_agy_model_command,
    parse_agy_models_output,
)

__version__ = "0.1.0"

__all__ = [
    "AgyModelsService",
    "AgySessionBusyError",
    "__version__",
    "inject_agy_model_command",
    "install",
    "parse_agy_models_output",
    "register_routes",
    "resolve_omnigent_dir",
    "status",
    "uninstall",
]
