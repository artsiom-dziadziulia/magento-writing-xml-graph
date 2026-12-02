"""MCP stdio server exposing Magento XML wiring tools."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import index as index_mod
from .index import contains_ci, filter_module, get_index

mcp = FastMCP(
    "magento-wiring",
    instructions=(
        "Magento 2 XML wiring (plugins, preferences, observers, webapi, routes) "
        "with multi-project indexes like Codebase Memory. "
        "Call list_projects to see indexes; pass project= to query tools. "
        "Omit project to use the default (MAGENTO_WIRING_DEFAULT_PROJECT / MAGENTO_ROOT). "
        "refresh_index() rebuilds default; refresh_index(root=..., name=...) upserts a project; "
        "delete_project removes one. Prefer module_wiring for a cheap overview."
    ),
)


def _dumps(data: Any, *, limit: int | None = None) -> str:
    if isinstance(data, list) and limit is not None:
        truncated = len(data) > limit
        payload: Any = {
            "count": len(data),
            "showing": min(len(data), limit),
            "items": data[:limit],
        }
        if truncated:
            payload["truncated"] = True
        data = payload
    return json.dumps(data, ensure_ascii=False, indent=2)


def _err(exc: BaseException) -> str:
    return _dumps({"error": str(exc)})


@mcp.tool()
def list_projects() -> str:
    """List registered wiring projects (name, root, code_path, loaded, module count)."""
    projects = index_mod.list_project_metas()
    return _dumps(
        {
            "projects": projects,
            "default": index_mod.default_project_name(),
            "count": len(projects),
        }
    )


@mcp.tool()
def delete_project(project: str) -> str:
    """Remove a wiring project from the registry and in-memory index."""
    try:
        return _dumps(index_mod.delete_project(project))
    except RuntimeError as exc:
        return _err(exc)


@mcp.tool()
def refresh_index(
    project: str | None = None,
    root: str | None = None,
    code_path: str | None = None,
    name: str | None = None,
) -> str:
    """Rebuild or upsert a wiring index.

    No args: rebuild default (MAGENTO_ROOT).
    root (+ optional code_path, name): create/update project and build.
    project/name only: rebuild a known registry project.
    """
    try:
        idx = index_mod.refresh_index(
            project=project, root=root, code_path=code_path, name=name
        )
        return _dumps(idx.stats())
    except RuntimeError as exc:
        return _err(exc)


@mcp.tool()
def index_stats(project: str | None = None) -> str:
    """Return counts for a wiring index (builds on first call). Optional project name."""
    try:
        return _dumps(get_index(project).stats())
    except RuntimeError as exc:
        return _err(exc)


@mcp.tool()
def list_modules(project: str | None = None) -> str:
    """List module directory names under the project's code_path that have etc/."""
    try:
        idx = get_index(project)
        return _dumps(
            {"project": idx.name, "modules": idx.modules, "count": len(idx.modules)}
        )
    except RuntimeError as exc:
        return _err(exc)


@mcp.tool()
def module_wiring(module: str, project: str | None = None) -> str:
    """Compact wiring card for one module (preferences/plugins/observers/webapi/routes counts + samples)."""
    try:
        idx = get_index(project)
    except RuntimeError as exc:
        return _err(exc)

    name = module.strip()
    if name.startswith("Aheadworks_"):
        name = name[len("Aheadworks_") :]
    elif name.startswith("Magento_"):
        name = name[len("Magento_") :]
    if name not in idx.modules:
        return _dumps(
            {
                "error": f"Unknown module: {module}",
                "project": idx.name,
                "hint": "Use list_modules",
            }
        )

    prefs = filter_module(idx.preferences, name)
    plugins = filter_module(idx.plugins, name)
    observers = filter_module(idx.observers, name)
    webapi = filter_module(idx.webapi, name)
    routes = filter_module(idx.routes, name)
    virtuals = filter_module(idx.virtual_types, name)

    return _dumps(
        {
            "project": idx.name,
            "module": name,
            "counts": {
                "preferences": len(prefs),
                "plugins": len(plugins),
                "virtualTypes": len(virtuals),
                "observers": len(observers),
                "webapi": len(webapi),
                "routes": len(routes),
            },
            "plugins_on_core_or_foreign": [
                {"target": p["target"], "name": p["name"], "type": p["type"], "area": p["area"]}
                for p in plugins
                if p.get("target") and not str(p["target"]).startswith(f"Aheadworks\\{name}\\")
            ][:25],
            "sample_preferences": [
                {"for": p["for"], "type": p["type"], "area": p["area"]} for p in prefs[:15]
            ],
            "sample_observers": [
                {"event": o["event"], "instance": o["instance"], "area": o["area"]}
                for o in observers[:15]
            ],
            "sample_webapi": [
                {
                    "method": w["httpMethod"],
                    "url": w["url"],
                    "service": w["service"],
                    "serviceMethod": w["serviceMethod"],
                }
                for w in webapi[:15]
            ],
            "routes": [
                {
                    "area": r["area"],
                    "frontName": r["frontName"],
                    "id": r["id"],
                    "router": r["router"],
                }
                for r in routes
            ],
        }
    )


@mcp.tool()
def list_plugins(
    module: str | None = None,
    target: str | None = None,
    plugin_type: str | None = None,
    limit: int = 50,
    project: str | None = None,
) -> str:
    """List di.xml plugins. Optional filters: module, target class substring, plugin type/class substring."""
    try:
        idx = get_index(project)
    except RuntimeError as exc:
        return _err(exc)
    rows = filter_module(idx.plugins, module)
    if target:
        rows = [r for r in rows if contains_ci(r.get("target", ""), target)]
    if plugin_type:
        rows = [r for r in rows if contains_ci(r.get("type", ""), plugin_type)]
    rows = sorted(rows, key=lambda r: (r.get("target", ""), r.get("sortOrder", "0"), r.get("name", "")))
    return _dumps(rows, limit=max(1, min(limit, 200)))


@mcp.tool()
def list_preferences(
    module: str | None = None,
    interface: str | None = None,
    limit: int = 50,
    project: str | None = None,
) -> str:
    """List di.xml preferences. Optional filters: module, interface/for substring."""
    try:
        idx = get_index(project)
    except RuntimeError as exc:
        return _err(exc)
    rows = filter_module(idx.preferences, module)
    if interface:
        rows = [r for r in rows if contains_ci(r.get("for", ""), interface) or contains_ci(r.get("type", ""), interface)]
    rows = sorted(rows, key=lambda r: r.get("for", ""))
    return _dumps(rows, limit=max(1, min(limit, 200)))


@mcp.tool()
def list_observers(
    module: str | None = None,
    event: str | None = None,
    limit: int = 50,
    project: str | None = None,
) -> str:
    """List events.xml observers. Optional filters: module, event name substring."""
    try:
        idx = get_index(project)
    except RuntimeError as exc:
        return _err(exc)
    rows = filter_module(idx.observers, module)
    if event:
        rows = [r for r in rows if contains_ci(r.get("event", ""), event)]
    rows = sorted(rows, key=lambda r: (r.get("event", ""), r.get("name", "")))
    return _dumps(rows, limit=max(1, min(limit, 200)))


@mcp.tool()
def list_webapi(
    module: str | None = None,
    limit: int = 50,
    project: str | None = None,
) -> str:
    """List webapi.xml routes (REST). Optional module filter."""
    try:
        idx = get_index(project)
    except RuntimeError as exc:
        return _err(exc)
    rows = filter_module(idx.webapi, module)
    rows = sorted(rows, key=lambda r: (r.get("url", ""), r.get("httpMethod", "")))
    return _dumps(rows, limit=max(1, min(limit, 200)))


@mcp.tool()
def list_routes(
    module: str | None = None,
    limit: int = 50,
    project: str | None = None,
) -> str:
    """List routes.xml frontNames (adminhtml/frontend). Optional module filter."""
    try:
        idx = get_index(project)
    except RuntimeError as exc:
        return _err(exc)
    rows = filter_module(idx.routes, module)
    rows = sorted(rows, key=lambda r: (r.get("area", ""), r.get("frontName", "")))
    return _dumps(rows, limit=max(1, min(limit, 200)))


def _ui_autostart_enabled() -> bool:
    flag = os.environ.get("MAGENTO_WIRING_UI_AUTOSTART", "1").strip().lower()
    return flag not in ("0", "false", "no", "off")


def _port_is_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.35):
            return True
    except OSError:
        return False


def _ensure_wiring_ui() -> None:
    """Start companion HTTP UI (default :9750) alongside MCP — same Cursor lifecycle as CBM Lens."""
    if not _ui_autostart_enabled():
        return
    host = os.environ.get("MAGENTO_WIRING_UI_HOST", "127.0.0.1")
    port = int(os.environ.get("MAGENTO_WIRING_UI_PORT", "9750"))
    if _port_is_open(host, port):
        return

    ui_bin = Path(sys.executable).resolve().parent / "magento-wiring-ui"
    if ui_bin.is_file():
        cmd = [str(ui_bin)]
    else:
        cmd = [sys.executable, "-m", "magento_wiring_mcp.webapp"]

    log_dir = Path.home() / ".cache" / "magento-wiring-mcp"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "ui.log"
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n--- autostart ui {host}:{port} ---\n")
        log.flush()
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            env=os.environ.copy(),
            close_fds=True,
        )


def main() -> None:
    # Eager build default so misconfig fails at startup with a clear error.
    get_index(force=True)
    _ensure_wiring_ui()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
