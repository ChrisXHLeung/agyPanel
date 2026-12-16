# om-plugin-agy-model-switcher

Standalone Omnigent plugin for inspecting active Antigravity native sessions and switching their model live via `tmux` (or saving `model_override` when asleep).

## Features

- **Routes (`register_routes`)**:
  - `GET /v1/usage/agy-models` — TTL-cached, singleflight wrapper around `agy models`, grouped into `Orchestrator`, `Gemini`, `Claude`, `GPT`, and `Other`.
  - `GET /v1/usage/agy-session/{session_id}` — Checks ownership, Antigravity session identity, live/busy `tmux` status, and active model resolution.
  - `POST /v1/usage/agy-session/{session_id}/model` — Injects `/model <model_id>` into a live idle `agy` TUI or persists `model_override` for the next launch when asleep (`409` if generating).
  - `GET /v1/usage/om-agy-model-switcher.js` — Serves the standalone Shadow DOM floating dock pill & popover script with `ETag` / `304` support.
- **Shared Floating UI Dock (`#omnigent-omplugin-dock`)**:
  - Mounts `#om-plugin-slot-agy-model-switcher` inside `#omnigent-omplugin-dock` and `#om-plugin-overlay-agy-model-switcher` on `document.body`.
  - Auto-shows only on Antigravity `/c/<id>` sessions and hides cleanly on non-Antigravity and auth routes.
- **Composable Installer & CLI**:
  - Idempotent `install`, `uninstall`, and `status` commands using `--omnigent-dir` or auto-detected `omnigent` package path.

## Usage

```bash
om-plugin-agy-model-switcher install
om-plugin-agy-model-switcher status
om-plugin-agy-model-switcher uninstall
```

Override the target package directory if needed:

```bash
om-plugin-agy-model-switcher install --omnigent-dir /path/to/omnigent
```

## Environment Variables

- `OMNIGENT_AGY_BIN`: Override path to the `agy` binary (falls back to `PATH`, then `~/.local/bin/agy`).
- `OMNIGENT_MODELS_CACHE_TTL_SECONDS`: Model catalog cache TTL in seconds (default `600`).
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS`: Subprocess timeout in seconds (default `20`).

## Interface Language

The widget follows the browser / OS language: Chinese when `navigator.languages[0]` starts with `zh`, English otherwise. API messages follow the `Accept-Language` header the same way and default to English.
