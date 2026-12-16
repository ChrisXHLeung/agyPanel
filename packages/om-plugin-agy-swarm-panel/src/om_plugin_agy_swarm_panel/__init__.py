"""Omnigent plugin for Antigravity native /swarm and subagent inspection."""

from .installer import install, resolve_omnigent_dir, status, uninstall
from .routes import register_routes

__all__ = [
    "__version__",
    "install",
    "register_routes",
    "resolve_omnigent_dir",
    "status",
    "uninstall",
]
__version__ = "0.2.0"
