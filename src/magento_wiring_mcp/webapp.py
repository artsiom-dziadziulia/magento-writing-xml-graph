"""Local web UI for Magento wiring index (companion to CBM Lens)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.routing import Route

from . import index as index_mod
from .galaxy import build_aheadworks_galaxy, build_module_galaxy
from .index import filter_module, get_index

STATIC_DIR = Path(__file__).parent / "static"


def _project_from_request(request: Request) -> str | None:
    q = request.query_params.get("project")
    if q is not None and q.strip():
        return q.strip()
    return None


def _module_payload(name: str, project: str | None = None) -> dict[str, Any] | None:
    idx = get_index(project)
    if name not in idx.modules:
        return None
    prefs = filter_module(idx.preferences, name)
    plugins = filter_module(idx.plugins, name)
    observers = filter_module(idx.observers, name)
    webapi = filter_module(idx.webapi, name)
    routes = filter_module(idx.routes, name)
    virtuals = filter_module(idx.virtual_types, name)
    foreign = [
        p
        for p in plugins
        if p.get("target") and not str(p["target"]).startswith(f"Aheadworks\\{name}\\")
    ]
    return {
        "project": idx.name,
        "module": name,
        "counts": {
            "preferences": len(prefs),
            "plugins": len(plugins),
            "virtualTypes": len(virtuals),
            "observers": len(observers),
            "webapi": len(webapi),
            "routes": len(routes),
            "foreignPlugins": len(foreign),
        },
        "preferences": prefs,
        "plugins": plugins,
        "virtualTypes": virtuals,
        "observers": observers,
        "webapi": webapi,
        "routes": routes,
        "foreignPlugins": foreign,
    }


async def api_projects(_request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "projects": index_mod.list_project_metas(),
            "default": index_mod.default_project_name(),
            "count": len(index_mod.list_project_metas()),
        }
    )


async def api_delete_project(request: Request) -> JSONResponse:
    name = request.path_params["name"]
    try:
        return JSONResponse(index_mod.delete_project(name))
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


async def api_stats(request: Request) -> JSONResponse:
    try:
        return JSONResponse(get_index(_project_from_request(request)).stats())
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


async def api_modules(request: Request) -> JSONResponse:
    try:
        idx = get_index(_project_from_request(request))
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    rows = []
    for name in idx.modules:
        rows.append(
            {
                "module": name,
                "preferences": len(filter_module(idx.preferences, name)),
                "plugins": len(filter_module(idx.plugins, name)),
                "observers": len(filter_module(idx.observers, name)),
                "webapi": len(filter_module(idx.webapi, name)),
                "routes": len(filter_module(idx.routes, name)),
            }
        )
    return JSONResponse({"project": idx.name, "modules": rows, "count": len(rows)})


async def api_module(request: Request) -> JSONResponse:
    name = request.path_params["name"]
    try:
        payload = _module_payload(name, _project_from_request(request))
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    if payload is None:
        return JSONResponse({"error": f"Unknown module: {name}"}, status_code=404)
    return JSONResponse(payload)


async def api_galaxy_aheadworks(request: Request) -> JSONResponse:
    try:
        return JSONResponse(build_aheadworks_galaxy(get_index(_project_from_request(request))))
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)


async def api_galaxy_module(request: Request) -> JSONResponse:
    name = request.path_params["name"]
    try:
        payload = build_module_galaxy(get_index(_project_from_request(request)), name)
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    if payload.get("error"):
        return JSONResponse(payload, status_code=404)
    return JSONResponse(payload)


async def api_refresh(request: Request) -> JSONResponse:
    body: dict[str, Any] = {}
    try:
        raw = await request.body()
        if raw:
            body = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    try:
        idx = index_mod.refresh_index(
            project=body.get("project") or _project_from_request(request),
            root=body.get("root"),
            code_path=body.get("code_path"),
            name=body.get("name"),
        )
        return JSONResponse(idx.stats())
    except RuntimeError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def page_home(_request: Request) -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


async def page_module(request: Request) -> HTMLResponse:
    name = request.path_params["name"]
    project = _project_from_request(request)
    try:
        idx = get_index(project)
    except RuntimeError:
        return RedirectResponse("/")
    if name not in idx.modules:
        return RedirectResponse("/" if not project else f"/?project={project}")
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


routes = [
    Route("/", page_home),
    Route("/module/{name}", page_module),
    Route("/api/projects", api_projects),
    Route("/api/projects/{name}", api_delete_project, methods=["DELETE"]),
    Route("/api/stats", api_stats),
    Route("/api/modules", api_modules),
    Route("/api/modules/{name}", api_module),
    Route("/api/galaxy/aheadworks", api_galaxy_aheadworks),
    Route("/api/galaxy/modules/{name}", api_galaxy_module),
    Route("/api/refresh", api_refresh, methods=["POST"]),
]

app = Starlette(routes=routes)


def main() -> None:
    import uvicorn

    get_index(force=True)
    host = os.environ.get("MAGENTO_WIRING_UI_HOST", "127.0.0.1")
    port = int(os.environ.get("MAGENTO_WIRING_UI_PORT", "9750"))
    print(f"Magento Wiring UI: http://{host}:{port}/  (CBM Lens usually :9749)")
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
