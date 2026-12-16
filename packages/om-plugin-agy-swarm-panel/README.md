# om-plugin-agy-swarm-panel

Composable Omnigent plugin that adds a read-only Antigravity Native `/swarm` and Subagent division-of-labor workspace:

- **Right-Edge Expandable Tab**: Independent vertically draggable `Swarm` tab anchored at `right: 0` (`localStorage["omnigent:omplugin-swarm-tab-y"]`) with live status dot, chevron (`‹`/`›`), and active/total count badge.
- **Non-Blocking Right-Side Drawer**: Clicking `.swarm-tab` always opens a non-blocking right-side drawer (`440px` default, no modal backdrop behind the drawer) with a draggable left-edge resize handle (`380px`–`min(760px, 85vw)`, persisted in `localStorage["omnigent:omplugin-swarm-drawer-width"]`).
  - Header includes an `Org chart ⤢` (`组织架构图 ⤢`) quick-launch button whenever organization chart data is available, alongside `Auto 5s`, `Refresh`, and close (`×`).
  - Default `Workflow` (`流程`) sub-tab renders the compact progress summary, an `Organization chart · N nodes` quick-launch card with an `Expand org chart ⤢` button (keeping the wide SVG org chart out of the narrow drawer), and the vertical Workflow Flowchart with recent handoffs.
  - `Details` (`分工`) sub-tab shows thread/member/subagent cards with an `Active only` filter; `Board (N)` (`留言板 (N)`) shows native Swarm board messages.
- **Independent Expandable Organization Chart Overlay**: Clicking `Org chart ⤢` or `Expand org chart ⤢` opens `.org-modal` (`min(1160px, 92vw)` × `min(84vh, 860px)`) over `.org-modal-backdrop` with a `Full ⛶` (`全屏 ⛶`) toggle (`96vw` × `94vh`), two-step `Esc` handling (closes `.org-modal` first while keeping the right drawer open, second `Esc` closes the drawer), `224×86` SVG nodes with kind pills (`Coord`/`Group`/`Worker`/`Monitor`/`Sub`), 2-line wrapped `<tspan>` task summaries, `✓ Done` status for completed workers, arrowhead markers, midpoint handoff pill labels, auto-fit (`Fit`), manual zoom (`50%`–`200%`) with click-and-drag panning, and a bottom interactive node inspector.

## Endpoints

- `GET /v1/usage/swarm`: Inspects native AGY `/swarm` directories (`plan.json`, `members.json`, `board.jsonl`, member `transcript.jsonl`) and Omnigent `ConversationStore` subagent trees for either the current session (`scope=session&session_id=...`) or recent sessions (`scope=global`).
- `GET /v1/usage/om-agy-swarm-panel.js`: Serves the standalone Shadow DOM widget mounting `#om-plugin-slot-agy-swarm-panel` (right-edge tab) and `#om-plugin-overlay-agy-swarm-panel` (backdrop + workspace panel).

## CLI

```bash
om-plugin-agy-swarm-panel status [--omnigent-dir /path/to/omnigent]
om-plugin-agy-swarm-panel install [--omnigent-dir /path/to/omnigent]
om-plugin-agy-swarm-panel uninstall [--omnigent-dir /path/to/omnigent]
```

## Path Resolution

All AGY brain and bridge directories are resolved dynamically at runtime without hardcoded user home paths:

- `Path.home() / ".gemini" / "antigravity-cli" / "brain"`
- `OMNIGENT_DATA_DIR / "antigravity-native"` (falling back to `Path.home() / ".omnigent" / "antigravity-native"`)

## Interface Language

The widget follows the browser / OS language: Chinese when `navigator.languages[0]` starts with `zh`, English otherwise. API messages follow the `Accept-Language` header the same way and default to English.
