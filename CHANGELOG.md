# Changelog

All notable changes to `agyPanel` (formerly `omPlugin`) are documented in this file.

## [v0.3.0] - 2026-12-16

### Consolidated into a single unified plugin (`om-plugin-agy`)
- Merged `om-plugin-agy-quota`, `om-plugin-agy-model-switcher`, and `om-plugin-agy-swarm-panel` into one installable package: [`om-plugin-agy`](packages/om-plugin-agy/README.md) (`0.3.0`).
- Removed the legacy split packages and older `dist/` archives.

### Unified UI & layout
- Removed the bottom-left floating dock pill (`omnigent-omplugin-dock`) in favor of a single right-edge vertically draggable `AGY` trigger tab (position persisted in `omnigent:omplugin-agy-tab-y`).
- Non-blocking resizable right-side drawer (draggable left edge `380px..min(760px, 85vw)`, persisted in `omnigent:omplugin-agy-drawer-width`).
- Docked **Quota & Live Session Model Switching** inside a collapsible section (`bottom_quota_model`) at the bottom of the right drawer, with individually collapsible `session_model` and `remaining_quota` sub-cards.
- Made every functional module in the drawer individually collapsible with chevron toggle, summary badge, and `localStorage` persistence (`omnigent:omplugin-agy-sections`).
- Kept the SVG **Organization Chart** as an independent pop-out modal (`.org-modal` with `Full ⛶`, `Handoffs`, `Fit`, zoom/pan, node inspector, and two-step `Esc` close).

### Installer migration
- `om-plugin-agy install` automatically removes legacy `# --- om-plugin:agy-quota:* ---`, `# --- om-plugin:agy-model-switcher:* ---`, and `# --- om-plugin:agy-swarm-panel:* ---` marker blocks from Omnigent while leaving unrelated `om-plugin:*` blocks intact.

---

## [v0.2.0] - 2026-12-16
- Added Workflow Flowchart, right-edge draggable tab, and independent pop-out auto-fit SVG Organization Chart to `om-plugin-agy-swarm-panel`, and unified `om-plugin-agy-quota` + `om-plugin-agy-model-switcher`.

## [v0.1.1] - 2026-12-16
- Follow browser display language (`navigator.languages[0]`: Chinese for `zh*`, English otherwise) and HTTP `Accept-Language` on backend messages; added English documentation.

## [v0.1.0] - 2026-12-16
- Initial release of three standalone Antigravity plugins for Omnigent (`om-plugin-agy-quota`, `om-plugin-agy-model-switcher`, `om-plugin-agy-swarm-panel`).
