# Magento Wiring MCP

MCP server that indexes Magento 2 `etc/*.xml` wiring:

- `di.xml` — preferences, plugins, virtualTypes
- `events.xml` — observers
- `webapi.xml` — REST routes
- `routes.xml` — frontNames

Supports **multiple named projects** (same idea as Codebase Memory `list_projects`): keep Aheadworks modules-tree and Magento core versions side by side.

Complements [Codebase Memory](https://github.com/DeusData/codebase-memory-mcp): CBM = PHP call graph; this server = Magento DI/events/API XML.

## Quick start

```bash
cd /media/ssdwork/Sites/magento-wiring-mcp
python3 -m venv .venv
.venv/bin/pip install -e .
```

Cursor / Claude MCP (stdio):

```json
{
  "mcpServers": {
    "magento-wiring": {
      "command": "/media/ssdwork/Sites/magento-wiring-mcp/.venv/bin/magento-wiring-mcp",
      "env": {
        "MAGENTO_ROOT": "/media/ssdwork/Sites/m249ee2/src",
        "MAGENTO_CODE_PATH": "app/code/Aheadworks",
        "MAGENTO_WIRING_DEFAULT_PROJECT": "default"
      }
    }
  }
}
```

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `MAGENTO_ROOT` | required for default seed | Magento `src/` (contains `app/code`) |
| `MAGENTO_CODE_PATH` | `app/code/Aheadworks` | Relative (or absolute) path to scan for the default project |
| `MAGENTO_WIRING_DEFAULT_PROJECT` | `default` | Registry name used when tools omit `project` |

Project metadata lives in `~/.cache/magento-wiring-mcp/projects.json`. Indexes stay in memory and rebuild on demand.

## Multi-project

```text
list_projects
refresh_index()                                    # rebuild default
refresh_index(root=..., code_path=..., name=...)   # upsert + build
refresh_index(project="magento-core-2.4.7")        # rebuild known
module_wiring("Catalog", project="magento-core-2.4.7")
delete_project(project="obsolete-name")
```

Example — keep AW default, add Magento core:

```python
# via MCP tools
refresh_index(
  root="/data/magento-core/2.4.7/src",
  code_path="app/code/Magento",
  name="magento-core-2.4.7",
)
```

Coordinator can still call `refresh_index` with empty args; that only rebuilds the default project and does not wipe others.

## Tools

| Tool | Purpose |
|---|---|
| `list_projects` / `delete_project` | Multi-project inventory |
| `module_wiring` | Cheap card for one module |
| `list_plugins` / `list_preferences` / `list_observers` | Filtered wiring |
| `list_webapi` / `list_routes` | API and frontName routes |
| `list_modules` / `index_stats` / `refresh_index` | Inventory / rebuild |

All read tools accept optional `project`.

## Web UI (companion to CBM Lens)

CBM Lens is usually `http://127.0.0.1:9749`. Wiring UI defaults to **9750**.

When Cursor starts `magento-wiring-mcp`, it **autostarts** the UI if the port is free. Disable with `MAGENTO_WIRING_UI_AUTOSTART=0`.

Manual:

```bash
MAGENTO_ROOT=/media/ssdwork/Sites/m249ee2/src \
  .venv/bin/magento-wiring-ui
```

Env: `MAGENTO_WIRING_UI_HOST` (default `127.0.0.1`), `MAGENTO_WIRING_UI_PORT` (default `9750`), `MAGENTO_WIRING_UI_AUTOSTART` (default `1`). Log: `~/.cache/magento-wiring-mcp/ui.log`.

Open `http://127.0.0.1:9750/` — project selector, module list, **Galaxy**, Tables, Refresh index.

## Smoke

```bash
MAGENTO_ROOT=/media/ssdwork/Sites/m249ee2/src \
  .venv/bin/python -c "
from magento_wiring_mcp.index import get_index, list_project_metas, refresh_index
i=get_index(force=True)
print(i.stats())
print(list_project_metas())
"
```
