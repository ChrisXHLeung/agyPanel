# agyPanel

Unified Antigravity (AGY) plugin ([`agyPanel`](https://github.com/ChrisXHLeung/agyPanel)) for Omnigent. Mounted in an isolated Shadow DOM (`#agypanel-root`), it unifies **Quota monitoring**, **Live Session Model Switching**, **Swarm/Subagent Workflow**, and the **Pop-Out SVG Organization Chart** into one non-blocking right-side workspace.

---

## Package

| Package | Version | What it does | API routes / frontend module | CLI command |
| --- | --- | --- | --- | --- |
| `agyPanel` | `0.5.0` | Unified Antigravity panel:<br>• **Universal Workflow Flowchart** for single-agent sessions (`update_steps`/`TodoWrite`/`update_plan`, `sys_journal_write_plan`, `exit_plan_mode`, or semantic execution trace) as well as Swarm/Subagent workflows<br>• **Swarm & Workflow drawer** via one right-edge draggable `agyPanel` tab (resizable left edge, no bottom-left floating dock)<br>• **Pop-out SVG Org Chart modal** (`.org-modal`, `Full ⛶`, zoom/pan, handoffs, node inspector + inline transcript log viewer, two-step `Esc`)<br>• **Quota & Model Switching dock** inside a collapsible card at the bottom of the drawer (5-hour/weekly quota bars + live `tmux` or asleep `model_override` switching)<br>• **Every drawer section individually collapsible** (`localStorage` persisted) | `GET /v1/usage/quota`<br>`GET /v1/usage/agy-models`<br>`GET /v1/usage/agy-session/{session_id}`<br>`POST /v1/usage/agy-session/{session_id}/model`<br>`GET /v1/usage/swarm`<br>`GET /v1/usage/swarm/transcript`<br>`GET /v1/usage/agypanel.js` | `agyPanel` (alias: `agypanel`) |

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

| Package | Wheel (`.whl`) | Source archive (`.tar.gz`) |
| --- | --- | --- |
| `agyPanel` | https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/agypanel-0.5.0-py3-none-any.whl | https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/agypanel-0.5.0.tar.gz |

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
  https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/agypanel-0.5.0-py3-none-any.whl
```

#### With `pip install`

```bash
/path/to/omnigent/bin/python -m pip install \
  https://github.com/ChrisXHLeung/agyPanel/raw/main/dist/agypanel-0.5.0-py3-none-any.whl
```

### 3. Option B: install directly from Git

#### With `uv pip install`

```bash
uv pip install --python /path/to/omnigent/bin/python \
  "git+https://github.com/ChrisXHLeung/agyPanel.git"
```

#### With `pip install`

```bash
/path/to/omnigent/bin/python -m pip install \
  "git+https://github.com/ChrisXHLeung/agyPanel.git"
```

---

## UI layout & shortcuts

- **Right-edge trigger tab (`agyPanel`)**: Drag vertically along the right edge to reposition (`localStorage["omnigent:agypanel-tab-y"]`), or click to open/close the non-blocking right drawer.
- **Resizable right drawer**: Drag the left edge (`380px..min(760px, 85vw)`, saved in `omnigent:agypanel-drawer-width`). Every drawer card—including `bottom_quota_model`, `session_model`, `remaining_quota`, Swarm progress, Organization quick-launch, Workflow flowchart, Details, Board, and Global—collapses independently (`omnigent:agypanel-sections`).
- **Quota & Model Switching dock**: Docked inside a collapsible box at the bottom of the right drawer (directly above the footer) for live model switching and 5-hour/weekly quota inspection.
- **Pop-out SVG Org Chart (`.org-modal`)**: Click **Expand org chart** (or the header chart button) to open an independent pannable/zoomable SVG chart modal (`Full ⛶`, `Handoffs`, `Fit`, node inspector).
- **Two-step `Esc`**: Press `Esc` once to close the pop-out Org Chart modal while keeping the drawer open; press `Esc` again to close the drawer.

---

## Upgrading from `om-plugin-agy` (`v0.3.0`) or older split packages

If you previously installed `om-plugin-agy` (`0.3.0`) or the older split packages (`om-plugin-agy-quota`, `om-plugin-agy-model-switcher`, `om-plugin-agy-swarm-panel`):

1. Install `agyPanel` `0.4.0` using Option A or Option B above.
2. Run `/path/to/omnigent/bin/agyPanel install` — this automatically cleans up any legacy `agy`, `agy-quota`, `agy-model-switcher`, and `agy-swarm-panel` marker blocks in `usage.py` and `app.py` before writing the `om-plugin:agyPanel` hook.
3. Optionally remove old packages from Omnigent's venv (`uv pip uninstall --python /path/to/omnigent/bin/python om-plugin-agy om-plugin-agy-quota om-plugin-agy-model-switcher om-plugin-agy-swarm-panel`) and restart `omnigent.service`.

See [CHANGELOG.md](CHANGELOG.md) for full release history.

---

## Mounting, status and uninstalling (CLI)

After installing `agyPanel`, run `install`. It idempotently hooks `agyPanel` into Omnigent's `server/routes/usage.py` and `server/app.py`, while preserving any unrelated `om-plugin:*` blocks.

> **Tip**: for a `uv tool install omnigent` environment the CLI executable lives in `~/.local/share/uv/tools/omnigent/bin/agyPanel` (or `agypanel`). You can also call `/path/to/omnigent/bin/python -m agypanel.cli`. If the Omnigent package directory is not detected automatically, add `--omnigent-dir /path/to/site-packages/omnigent`.

### Mount (`install`)

```bash
/path/to/omnigent/bin/agyPanel install
```

### Check mount status (`status`)

```bash
/path/to/omnigent/bin/agyPanel status
```

### Remove hooks (`uninstall`)

```bash
/path/to/omnigent/bin/agyPanel uninstall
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
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS`: timeout for `agy` subprocess calls (seconds, default `20`)
- `OMNIGENT_DATA_DIR`: Omnigent data directory (defaults to `~/.omnigent`)

---

## Development and tests

```bash
PYTHONPATH=src /path/to/omnigent/bin/python -m unittest discover -s tests -v
```

---

## License

Released under the [MIT License](LICENSE).
