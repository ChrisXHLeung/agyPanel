# agyPanel — Unified Antigravity (AGY) Plugin for Omnigent

Single composable PEP-517 plugin ([`om-plugin-agy`](packages/om-plugin-agy/README.md)) in [agyPanel](https://github.com/ChrisXHLeung/agyPanel) for Omnigent. Mounted in an isolated Shadow DOM (`#om-plugin-agy-root`), it unifies **Quota monitoring**, **Live Session Model Switching**, **Swarm/Subagent Workflow**, and the **Pop-Out SVG Organization Chart** in one non-blocking right-side drawer.

---

## Package

| Package | Version | What it does | API routes / frontend module | CLI command |
| --- | --- | --- | --- | --- |
| `om-plugin-agy` | `0.3.0` | Unified Antigravity panel:<br>• **Swarm & Workflow drawer** via one right-edge draggable `AGY` tab (resizable left edge, no bottom-left floating dock)<br>• **Pop-out SVG Org Chart modal** (`.org-modal`, `Full ⛶`, zoom/pan, handoffs, node inspector, two-step `Esc`)<br>• **Quota & Model Switching dock** inside a collapsible card at the bottom of the drawer (5-hour/weekly quota bars + live `tmux` or asleep `model_override` switching)<br>• **Every drawer section individually collapsible** (`localStorage` persisted) | `GET /v1/usage/quota`<br>`GET /v1/usage/agy-models`<br>`GET /v1/usage/agy-session/{session_id}`<br>`POST /v1/usage/agy-session/{session_id}/model`<br>`GET /v1/usage/swarm`<br>`GET /v1/usage/om-agy-panel.js` | `om-plugin-agy` |

> Requirements: Python `>= 3.12` and `fastapi >= 0.110` (the Omnigent runtime environment already provides both).

## Interface language

The UI follows the language of the user's browser / operating system:

- If the browser's preferred language (`navigator.languages[0]`) is Chinese (`zh`, `zh-CN`, `zh-TW`, …), the UI is shown in **Chinese**.
- For any other language, the UI is shown in **English**.
- Messages returned by the API (errors, switch results, subagent activity) follow the request's `Accept-Language` header the same way, and default to English.

No configuration is needed; change the browser or OS display language and reload the page.

---

## Direct downloads (`dist/`)

Build artifacts are committed under `dist/` and can be installed directly with `pip` or `uv`:

| Plugin | Wheel (`.whl`) | Source archive (`.tar.gz`) |
| --- | --- | --- |
| `om-plugin-agy` | https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/om_plugin_agy-0.3.0-py3-none-any.whl | https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/om_plugin_agy-0.3.0.tar.gz |

---

## Installation

### 1. Find Omnigent's Python

If Omnigent was installed with `uv tool install omnigent`, the plugin must be installed into Omnigent's own virtual environment (usually `~/.local/share/uv/tools/omnigent/bin/python`; confirm with `head -n 1 $(which omnigent)`):

```bash
OMNIGENT_PY="$HOME/.local/share/uv/tools/omnigent/bin/python"
OMNIGENT_BIN="$HOME/.local/share/uv/tools/omnigent/bin"
```

### 2. Option A: install the wheel directly (recommended, no Git needed)

#### With `uv pip install` (pass `--python /path/to/omnigent/bin/python`)

```bash
uv pip install --python /path/to/omnigent/bin/python \
  https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/om_plugin_agy-0.3.0-py3-none-any.whl
```

#### With `pip install`

```bash
/path/to/omnigent/bin/python -m pip install \
  https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/om_plugin_agy-0.3.0-py3-none-any.whl
```

### 3. Option B: install from Git subdirectory

#### With `uv pip install`

```bash
uv pip install --python /path/to/omnigent/bin/python \
  "git+https://github.com/ChrisXHLeung/agyPanel.git#subdirectory=packages/om-plugin-agy"
```

#### With `pip install`

```bash
/path/to/omnigent/bin/python -m pip install \
  "git+https://github.com/ChrisXHLeung/agyPanel.git#subdirectory=packages/om-plugin-agy"
```

---

## UI layout & shortcuts

- **Right-edge trigger tab (`AGY`)**: Drag vertically along the right edge to reposition (`localStorage["omnigent:omplugin-agy-tab-y"]`), or click to open/close the non-blocking right drawer.
- **Resizable right drawer**: Drag the left edge (`380px..min(760px, 85vw)`, saved in `omnigent:omplugin-agy-drawer-width`). Every drawer card—including `bottom_quota_model`, `session_model`, `remaining_quota`, Swarm progress, Organization quick-launch, Workflow flowchart, Details, Board, and Global—collapses independently (`omnigent:omplugin-agy-sections`).
- **Quota & Model Switching dock**: Docked inside a collapsible box at the bottom of the right drawer (directly above the footer) for live model switching and 5-hour/weekly quota inspection.
- **Pop-out SVG Org Chart (`.org-modal`)**: Click **Expand org chart** (or the header chart button) to open an independent pannable/zoomable SVG chart modal (`Full ⛶`, `Handoffs`, `Fit`, node inspector).
- **Two-step `Esc`**: Press `Esc` once to close the pop-out Org Chart modal while keeping the drawer open; press `Esc` again to close the drawer.

---

## Upgrading from `v0.1.x` / `v0.2.0`

If you previously installed the split packages (`om-plugin-agy-quota`, `om-plugin-agy-model-switcher`, `om-plugin-agy-swarm-panel`):

1. Install the unified `om-plugin-agy` `0.3.0` package using Option A or Option B above.
2. Run `/path/to/omnigent/bin/om-plugin-agy install` — this automatically cleans up any legacy `agy-quota`, `agy-model-switcher`, and `agy-swarm-panel` marker blocks in `usage.py` and `app.py` before writing the single `om-plugin:agy` hook.
3. Optionally remove old packages from Omnigent's venv (`uv pip uninstall --python /path/to/omnigent/bin/python om-plugin-agy-quota om-plugin-agy-model-switcher om-plugin-agy-swarm-panel`) and restart `omnigent.service`.

See [CHANGELOG.md](CHANGELOG.md) for full release history.

---

## Mounting, status and uninstalling (CLI)

After installing `om-plugin-agy`, run `install`. It idempotently hooks `om-plugin-agy` into Omnigent's `server/routes/usage.py` and `server/app.py`, and automatically removes any legacy `om-plugin:agy-quota`, `om-plugin:agy-model-switcher`, or `om-plugin:agy-swarm-panel` marker blocks while preserving other `om-plugin:*` blocks.

> **Tip**: for a `uv tool install omnigent` environment the CLI executable lives in `~/.local/share/uv/tools/omnigent/bin/om-plugin-agy`. You can also call `/path/to/omnigent/bin/python -m om_plugin_agy.cli`. If the Omnigent package directory is not detected automatically, add `--omnigent-dir /path/to/site-packages/omnigent`.

### Mount (`install`)

```bash
/path/to/omnigent/bin/om-plugin-agy install
```

### Check mount status (`status`)

```bash
/path/to/omnigent/bin/om-plugin-agy status
```

### Remove hooks (`uninstall`)

```bash
/path/to/omnigent/bin/om-plugin-agy uninstall
```

---

## Restart Omnigent to apply changes

After `install` or `uninstall`, restart the user-level systemd service so the updated routes and frontend script are loaded:

```bash
systemctl --user restart omnigent.service
systemctl --user status omnigent.service
```

---

## Environment variables (optional)

- `OMNIGENT_AGY_BIN`: explicit path to the `agy` executable (defaults to searching `PATH`, then `~/.local/bin/agy`)
- `OMNIGENT_QUOTA_CACHE_TTL_SECONDS`: quota cache TTL in seconds (default `120`)
- `OMNIGENT_MODELS_CACHE_TTL_SECONDS`: model list cache TTL in seconds (default `600`)
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS`: timeout for `agy` subprocess calls in seconds (default `20`)
- `OMNIGENT_DATA_DIR`: Omnigent data directory (defaults to `~/.omnigent`)

---

## Development and tests

```bash
cd packages/om-plugin-agy
PYTHONPATH=src /path/to/omnigent/bin/python -m unittest discover -s tests -v
```

---

## License

Released under the [MIT License](LICENSE).
