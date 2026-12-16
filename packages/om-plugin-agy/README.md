# `om-plugin-agy` (`0.3.0`)

Unified standalone Antigravity (AGY) plugin ([agyPanel](https://github.com/ChrisXHLeung/agyPanel)) for Omnigent, combining all three AGY features into one installable PEP-517 package and one non-blocking right-side workspace:

1. **Swarm & Subagent Workflow** — Read-only live coordination inspector for Antigravity native `/swarm` (`plan.json`, `members.json`, `board.jsonl`, `update_steps`, member transcripts) and the Omnigent subagent tree, with Workflow Flowchart, Details, Board, and Global tabs.
2. **Pop-Out SVG Organization Chart** — Independent resizable/fullscreen SVG org chart modal (`.org-modal`) with auto-fit layout, zoom/pan, handoff edges, and clicked-node inspector (`Esc` closes the modal first, then the drawer).
3. **Quota & Live Session Model Switcher** — 5-hour and weekly AGY pool quota bars (singleflight + TTL cache) and live Antigravity model switching (via `tmux` when running, or `model_override` when asleep), docked together inside a collapsible card at the bottom of the right-side drawer.

---

## UI Highlights

- **Single right-edge trigger tab (`AGY`)**: Vertically draggable along the right viewport edge (`localStorage["omnigent:omplugin-agy-tab-y"]`). No bottom-left floating dock pill.
- **Resizable, non-blocking right drawer**: Drag the left edge (`380px..min(760px, 85vw)`, persisted in `localStorage["omnigent:omplugin-agy-drawer-width"]`) without obscuring main chat interactions.
- **Per-module collapsible sections**: Every card in the drawer (`bottom_quota_model`, `session_model`, `remaining_quota`, workflow/org-launch/details/board modules) collapses/expands independently and persists state in `localStorage["omnigent:omplugin-agy-sections"]`.
- **Automatic browser / request language**: Follows `navigator.languages[0]` (`zh*` -> Chinese, otherwise English) on the frontend and `Accept-Language` on backend API messages.

---

## API Routes & Frontend Asset

- `GET /v1/usage/quota` — Cached AGY 5-hour and weekly quota pools (`stale-while-revalidate` + singleflight)
- `GET /v1/usage/agy-models` — Available AGY models grouped by family
- `GET /v1/usage/agy-session/{session_id}` — Session status (`is_antigravity`, `live`, `busy`, `current_model`, `model_override`)
- `POST /v1/usage/agy-session/{session_id}/model` — Switch session model live via `tmux` or persist `model_override` when asleep
- `GET /v1/usage/swarm` — Session/global `/swarm` & subagent tree, workflow steps, handoffs, and SVG `org_chart` graph
- `GET /v1/usage/om-agy-panel.js` — Unified Shadow DOM UI script (ETag + `304 Not Modified`)

---

## CLI (`om-plugin-agy`)

```bash
/path/to/omnigent/bin/om-plugin-agy status
/path/to/omnigent/bin/om-plugin-agy install
/path/to/omnigent/bin/om-plugin-agy uninstall
```

Running `install` idempotently hooks `om-plugin-agy` into Omnigent's `server/routes/usage.py` and `server/app.py`, and automatically removes any legacy `om-plugin:agy-quota`, `om-plugin:agy-model-switcher`, and `om-plugin:agy-swarm-panel` marker blocks while leaving unrelated `om-plugin:*` blocks untouched. Pass `--omnigent-dir /path/to/site-packages/omnigent` if auto-detection is not in the active environment.

---

## Optional Environment Variables

- `OMNIGENT_AGY_BIN`: Explicit path to the `agy` executable (defaults to `PATH`, then `~/.local/bin/agy`)
- `OMNIGENT_QUOTA_CACHE_TTL_SECONDS`: Quota cache TTL in seconds (default `120`)
- `OMNIGENT_MODELS_CACHE_TTL_SECONDS`: Model list cache TTL in seconds (default `600`)
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS`: Timeout in seconds for `agy` subprocess calls (default `20`)
- `OMNIGENT_DATA_DIR`: Omnigent runtime data directory (defaults to `~/.omnigent`)

---

## Tests

```bash
cd packages/om-plugin-agy
PYTHONPATH=src /path/to/omnigent/bin/python -m unittest discover -s tests -v
```
