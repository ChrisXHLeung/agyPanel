# Changelog

All notable changes to `agyPanel` (formerly `omPlugin` / `om-plugin-agy`) are documented in this file.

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
