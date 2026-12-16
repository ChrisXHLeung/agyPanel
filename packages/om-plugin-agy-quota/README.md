# om-plugin-agy-quota

Standalone PEP-517 plugin for Omnigent providing:

- `GET /v1/usage/quota` — async singleflight + TTL-cached wrapper around `agy -p /quota`
- `GET /v1/usage/om-agy-quota.js` — standalone Shadow DOM floating pill (`#om-plugin-slot-agy-quota`) inside the shared `#omnigent-omplugin-dock` and expandable quota popover card (`#om-plugin-overlay-agy-quota`)
- Idempotent marker-based installer (`install`, `uninstall`, `status`) compatible with sibling `om-plugin-*` packages

## CLI Usage

```bash
om-plugin-agy-quota status
om-plugin-agy-quota install
om-plugin-agy-quota uninstall
om-plugin-agy-quota install --omnigent-dir /path/to/omnigent
```

## Environment Variables

- `OMNIGENT_AGY_BIN` — explicit path to the `agy` binary (falls back to `shutil.which("agy")` and `~/.local/bin/agy`)
- `OMNIGENT_QUOTA_CACHE_TTL_SECONDS` — cache TTL in seconds (default: `120`)
- `OMNIGENT_QUOTA_TIMEOUT_SECONDS` — subprocess timeout in seconds (default: `20`)

## Development & Tests

```bash
PYTHONPATH=src /path/to/omnigent/bin/python -m unittest discover -s tests -v
```

## Interface Language

The widget follows the browser / OS language: Chinese when `navigator.languages[0]` starts with `zh`, English otherwise. API messages follow the `Accept-Language` header the same way and default to English.
