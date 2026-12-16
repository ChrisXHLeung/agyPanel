# Changelog

All notable changes to `agyPanel` (formerly `omPlugin` / `om-plugin-agy`) are documented in this file.

## [v0.5.0] - 2026-12-16

### Universal Workflow Flowchart for single-agent & multi-agent sessions
- Extended `load_session_swarm_payload` and `build_workflow` so **every active or historical session** — including standard single-agent conversations with no Swarm and no Subagents (`mode: "single"`) — displays a visual Workflow Flowchart showing how the AI broke down the task, total step count, and current active step.
- Added multi-source single-agent workflow extraction in strict priority order:
  1. Explicit checklists (`update_steps`, `TodoWrite`, `update_plan`) read from `ConversationStore` items and `transcript_full.jsonl` first (fixing compact `transcript.jsonl` argument truncation).
  2. Session journal plans & step updates (`sys_journal_write_plan` / `sys_journal_write_status`).
  3. Markdown plans from `exit_plan_mode` (`parse_plan_markdown_steps`).
  4. Semantic execution-phase trace (`execution_trace`) grouping consecutive inspect, edit, verify, wait, and action tool calls.
- Upgraded `widget.py` with a segmented per-step progress bar (`.prog-seg-bar`), step-count progress badges on the right-edge `agyPanel` tab, streamlined single-agent drawer view (without empty `Details`/`Org chart` tabs), and single-agent entries in **Global recent**.

---

## [v0.4.1] - 2026-12-16

### Fix Org Chart `View session` 404 & add inline `/swarm` worker transcript viewer
- Fixed `build_org_chart`, `build_workflow`, and `_make_workflow_owner` so raw AGY brain UUIDs are never emitted as `session_id`; only canonical Omnigent `ConversationStore` IDs link to `/c/<id>`.
- Added `GET /v1/usage/swarm/transcript` (with session ownership auth checks) and an inline **View log →** / **查看日志 →** reader inside the Organization Chart node inspector so native `/swarm` workers (such as `monitor`) without a separate Omnigent session row can be inspected directly without leaving the chart.

---

## [v0.4.0] - 2026-12-16

### Full rename & single-package repository layout
- Renamed the PEP-517 distribution package, Python import package, CLI, routes, Shadow DOM root, `localStorage` keys, and UI labels to **`agyPanel`**:
  - Distribution name: `agyPanel` (`0.4.0`), artifacts `agypanel-0.4.0-py3-none-any.whl` and `agypanel-0.4.0.tar.gz`.
  - Import package: `agypanel` under root `src/agypanel/`.
  - CLI commands: `agyPanel` and `agypanel`.
  - Frontend route & markers: `/v1/usage/agypanel.js`, `window.__AGY_PANEL__`, `#agypanel-root`, `omnigent:agypanel-*`, `# --- om-plugin:agyPanel:* ---`.
  - Flattened repository layout so `pyproject.toml`, `src/agypanel/`, and `tests/` live directly at the repository root (installable directly via `git+https://github.com/ChrisXHLeung/agyPanel.git`).
- Updated `agyPanel install` to automatically clean up legacy `om-plugin:agy` (`0.3.0`) as well as `agy-quota`, `agy-model-switcher`, and `agy-swarm-panel` marker blocks.

---

## [v0.3.0] - 2026-12-16

### Consolidated into a single unified plugin (`om-plugin-agy`)
- Merged `om-plugin-agy-quota`, `om-plugin-agy-model-switcher`, and `om-plugin-agy-swarm-panel` into one installable package (`0.3.0`).
- Removed the bottom-left floating dock pill in favor of one right-edge vertically draggable trigger tab and a non-blocking resizable right drawer.
- Docked **Quota & Live Session Model Switching** inside a collapsible card (`bottom_quota_model`) at the bottom of the right drawer, with individually collapsible `session_model` and `remaining_quota` sub-cards.
- Made every functional module in the drawer individually collapsible with chevron toggle, summary badge, and `localStorage` persistence.
- Kept the SVG **Organization Chart** as an independent pop-out modal (`.org-modal` with `Full ⛶`, `Handoffs`, `Fit`, zoom/pan, node inspector, and two-step `Esc` close).

---

## [v0.2.0] - 2026-12-16
- Added Workflow Flowchart, right-edge draggable tab, and independent pop-out auto-fit SVG Organization Chart, and unified quota + live model switcher.

## [v0.1.1] - 2026-12-16
- Follow browser display language (`navigator.languages[0]`: Chinese for `zh*`, English otherwise) and HTTP `Accept-Language` on backend messages; added English documentation.

## [v0.1.0] - 2026-12-16
- Initial release of three standalone Antigravity plugins for Omnigent (`om-plugin-agy-quota`, `om-plugin-agy-model-switcher`, `om-plugin-agy-swarm-panel`).
