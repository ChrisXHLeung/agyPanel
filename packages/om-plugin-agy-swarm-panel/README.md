# om-plugin-agy-swarm-panel

Composable Omnigent plugin that adds a read-only Antigravity Native `/swarm` and Subagent division-of-labor inspection panel (`Swarm` pill + 420px right-side slide-out drawer).

## Endpoints

- `GET /v1/usage/swarm`: Inspects native AGY `/swarm` directories (`plan.json`, `members.json`, `board.jsonl`, member `transcript.jsonl`) and Omnigent `ConversationStore` subagent trees for either the current session (`scope=session&session_id=...`) or recent sessions (`scope=global`).
- `GET /v1/usage/om-agy-swarm-panel.js`: Serves the standalone Shadow DOM widget mounted into the shared `#omnigent-omplugin-dock` (`#om-plugin-slot-agy-swarm-panel`) and `#om-plugin-overlay-agy-swarm-panel`.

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
