# omPlugin — Standalone Antigravity (AGY) Plugins for Omnigent

Three independent, composable PEP-517 plugins for [Omnigent](https://github.com/ChrisXHLeung/omPlugin). They share a floating dock (`#omnigent-omplugin-dock`) and mount in isolated Shadow DOM, so each one can be installed, checked and cleanly uninstalled on its own without affecting the others.

---

## Plugins

| Package | Version | What it does | API routes / frontend module | CLI command |
| --- | --- | --- | --- | --- |
| `om-plugin-agy-quota` | `0.1.1` | Shows the Antigravity CLI 5-hour and weekly quota (singleflight + TTL cache) as a dock pill with a detailed quota popover | `GET /v1/usage/quota`<br>`GET /v1/usage/om-agy-quota.js` | `om-plugin-agy-quota` |
| `om-plugin-agy-model-switcher` | `0.1.1` | Inspects the current Antigravity native session and its active model; switches the model live through `tmux`, or saves `model_override` for the next launch when the session is asleep | `GET /v1/usage/agy-models`<br>`GET /v1/usage/agy-session/{session_id}`<br>`POST /v1/usage/agy-session/{session_id}/model`<br>`GET /v1/usage/om-agy-model-switcher.js` | `om-plugin-agy-model-switcher` |
| `om-plugin-agy-swarm-panel` | `0.2.0` | Read-only view of Antigravity native `/swarm` coordination (`plan.json`, `members.json`, `board.jsonl`, `update_steps`, member transcripts) and the subagent tree: right-edge draggable tab, resizable non-blocking right drawer with Workflow Flowchart / Details / Board, plus an independent pop-out auto-fit SVG Organization Chart | `GET /v1/usage/swarm`<br>`GET /v1/usage/om-agy-swarm-panel.js` | `om-plugin-agy-swarm-panel` |

> Requirements: Python `>= 3.12` and `fastapi >= 0.110` (the Omnigent runtime environment already provides both).

## Interface language

The UI follows the language of the user's browser / operating system:

- If the browser's preferred language (`navigator.languages[0]`) is Chinese (`zh`, `zh-CN`, `zh-TW`, …), the widgets are shown in **Chinese**.
- For any other language, the widgets are shown in **English**.
- Messages returned by the API (errors, switch results, subagent activity) follow the request's `Accept-Language` header the same way, and default to English.

No configuration is needed; change the browser or OS display language and reload the page.

---

## Direct downloads (`dist/`)

All build artifacts are committed under `dist/` and can be downloaded from GitHub or installed remotely with `pip` / `uv`:

| Plugin | Wheel (`.whl`) | Source archive (`.tar.gz`) |
| --- | --- | --- |
| `om-plugin-agy-quota` | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.1-py3-none-any.whl | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.1.tar.gz |
| `om-plugin-agy-model-switcher` | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.1-py3-none-any.whl | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.1.tar.gz |
| `om-plugin-agy-swarm-panel` | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.2.0-py3-none-any.whl | https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.2.0.tar.gz |

---

## Installation

### 1. Find Omnigent's Python

If Omnigent was installed with `uv tool install omnigent`, the plugins must be installed into Omnigent's own virtual environment (usually `~/.local/share/uv/tools/omnigent/bin/python`; confirm with `head -n 1 $(which omnigent)`):

```bash
OMNIGENT_PY="$HOME/.local/share/uv/tools/omnigent/bin/python"
OMNIGENT_BIN="$HOME/.local/share/uv/tools/omnigent/bin"
```

### 2. Option A: install the wheels directly (recommended, no Git needed)

#### With `uv pip install` (pass `--python /path/to/omnigent/bin/python`)

```bash
# Install all three plugins at once
uv pip install --python /path/to/omnigent/bin/python \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.1-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.1-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.2.0-py3-none-any.whl
```

Or install only the plugins you need:

```bash
# agy-quota only
uv pip install --python /path/to/omnigent/bin/python https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.1-py3-none-any.whl

# agy-model-switcher only
uv pip install --python /path/to/omnigent/bin/python https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.1-py3-none-any.whl

# agy-swarm-panel only
uv pip install --python /path/to/omnigent/bin/python https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.2.0-py3-none-any.whl
```

#### With `pip install`

```bash
# Run inside the Omnigent virtual environment, or call its python -m pip explicitly
/path/to/omnigent/bin/python -m pip install \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_quota-0.1.1-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_model_switcher-0.1.1-py3-none-any.whl \
  https://github.com/ChrisXHLeung/omPlugin/raw/main/dist/om_plugin_agy_swarm_panel-0.2.0-py3-none-any.whl
```

### 3. Option B: install from Git subdirectories

#### With `uv pip install`

```bash
uv pip install --python /path/to/omnigent/bin/python \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-quota" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-model-switcher" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-swarm-panel"
```

#### With `pip install`

```bash
/path/to/omnigent/bin/python -m pip install \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-quota" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-model-switcher" \
  "git+https://github.com/ChrisXHLeung/omPlugin.git#subdirectory=packages/om-plugin-agy-swarm-panel"
```

---

## Mounting, status and uninstalling (CLI)

After installing the Python packages, run each plugin's `install` command. It idempotently hooks the plugin into Omnigent's `server/routes/usage.py` and `server/app.py` using its own marker block, so several plugins can coexist and be removed individually.

> **Tip**: for a `uv tool install omnigent` environment the CLI executables live in `/path/to/omnigent/bin/` (for example `~/.local/share/uv/tools/omnigent/bin/`). You can also call `/path/to/omnigent/bin/python -m <module>.cli`. If the Omnigent package directory is not detected automatically, add `--omnigent-dir /path/to/site-packages/omnigent`.

### Mount a plugin (`install`)

```bash
/path/to/omnigent/bin/om-plugin-agy-quota install
/path/to/omnigent/bin/om-plugin-agy-model-switcher install
/path/to/omnigent/bin/om-plugin-agy-swarm-panel install
```

### Check mount status (`status`)

```bash
/path/to/omnigent/bin/om-plugin-agy-quota status
/path/to/omnigent/bin/om-plugin-agy-model-switcher status
/path/to/omnigent/bin/om-plugin-agy-swarm-panel status
```

### Remove the hooks (`uninstall`)

```bash
/path/to/omnigent/bin/om-plugin-agy-quota uninstall
/path/to/omnigent/bin/om-plugin-agy-model-switcher uninstall
/path/to/omnigent/bin/om-plugin-agy-swarm-panel uninstall
```

---

## Restart Omnigent to apply changes

After `install` or `uninstall`, restart the user-level systemd service so the updated routes and frontend scripts are loaded:

```bash
systemctl --user restart omnigent.service
systemctl --user status omnigent.service
```

---

## Environment variables (optional)

- `OMNIGENT_AGY_BIN`: explicit path to the `agy` executable (defaults to searching `PATH`, then `~/.local/bin/agy`)
- `OMNIGENT_QUOTA_CACHE_TTL_SECONDS`: quota cache TTL for `om-plugin-agy-quota` (seconds, default `120`)
- `OMNIGENT_MODELS_CACHE_TTL_SECONDS`: model list cache TTL for `om-plugin-agy-model-switcher` (seconds, default `600`)
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS`: timeout for `agy` subprocess calls (seconds, default `20`)
- `OMNIGENT_DATA_DIR`: Omnigent data directory (`om-plugin-agy-swarm-panel` falls back to `~/.omnigent/antigravity-native`)

---

## Development and tests

```bash
cd packages/<plugin>
PYTHONPATH=src /path/to/omnigent/bin/python -m unittest discover -s tests -v
```

---

## License

Released under the [MIT License](LICENSE).
