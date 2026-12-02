"""Scan Magento module etc/ trees and build in-memory wiring indexes (multi-project)."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .parsers import area_from_path, parse_di, parse_events, parse_routes, parse_webapi

# Prefer MAGENTO_WIRING_CACHE_DIR (Compose should mount a host volume here) so
# multi-project registry survives gateway recreate; else ~/.cache/...
_CACHE_DIR = Path(
    os.environ.get("MAGENTO_WIRING_CACHE_DIR")
    or (Path.home() / ".cache" / "magento-wiring-mcp")
).expanduser()
_REGISTRY_PATH = _CACHE_DIR / "projects.json"
_NAME_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass
class ProjectMeta:
    name: str
    root: str
    code_path: str
    updated_at: float = 0.0


@dataclass
class WiringIndex:
    name: str
    root: Path
    code_path: Path
    built_at: float = 0.0
    modules: list[str] = field(default_factory=list)
    preferences: list[dict[str, Any]] = field(default_factory=list)
    plugins: list[dict[str, Any]] = field(default_factory=list)
    virtual_types: list[dict[str, Any]] = field(default_factory=list)
    observers: list[dict[str, Any]] = field(default_factory=list)
    webapi: list[dict[str, Any]] = field(default_factory=list)
    routes: list[dict[str, Any]] = field(default_factory=list)

    def stats(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "project": self.name,
            "root": str(self.root),
            "code_path": str(self.code_path),
            "modules": len(self.modules),
            "preferences": len(self.preferences),
            "plugins": len(self.plugins),
            "virtualTypes": len(self.virtual_types),
            "observers": len(self.observers),
            "webapi": len(self.webapi),
            "routes": len(self.routes),
            "built_at": self.built_at,
        }


def default_project_name() -> str:
    return os.environ.get("MAGENTO_WIRING_DEFAULT_PROJECT", "default").strip() or "default"


def sanitize_project_name(raw: str) -> str:
    cleaned = _NAME_SAFE.sub("-", raw.strip()).strip("-._")
    return cleaned or "project"


def suggest_name_from_root(root: Path) -> str:
    return sanitize_project_name(root.resolve().name)


def resolve_paths(root: str | Path, code_path: str | None = None) -> tuple[Path, Path]:
    """Resolve (magento_root, absolute code vendor path). code_path may be relative to root."""
    root_p = Path(root).expanduser().resolve()
    if not root_p.is_dir():
        raise RuntimeError(f"Root is not a directory: {root_p}")
    rel = code_path if code_path is not None else os.environ.get("MAGENTO_CODE_PATH", "app/code/Aheadworks")
    code_p = Path(rel).expanduser()
    if not code_p.is_absolute():
        code_p = (root_p / code_p).resolve()
    else:
        code_p = code_p.resolve()
    if not code_p.is_dir():
        raise RuntimeError(f"Code path not found: {code_p}")
    return root_p, code_p


def resolve_code_root() -> tuple[Path, Path]:
    """Return (magento_root, code_vendor_path) from env (default project seed)."""
    root = os.environ.get("MAGENTO_ROOT", "").strip()
    if not root:
        raise RuntimeError(
            "MAGENTO_ROOT is not set or not a directory. "
            "Example: MAGENTO_ROOT=/media/ssdwork/Sites/m249ee2/src"
        )
    return resolve_paths(root, os.environ.get("MAGENTO_CODE_PATH", "app/code/Aheadworks"))


def _load_registry() -> dict[str, ProjectMeta]:
    if not _REGISTRY_PATH.is_file():
        return {}
    try:
        raw = json.loads(_REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    projects = raw.get("projects", raw if isinstance(raw, list) else [])
    out: dict[str, ProjectMeta] = {}
    for item in projects:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        out[str(item["name"])] = ProjectMeta(
            name=str(item["name"]),
            root=str(item.get("root", "")),
            code_path=str(item.get("code_path", "")),
            updated_at=float(item.get("updated_at") or 0),
        )
    return out


def _save_registry(registry: dict[str, ProjectMeta]) -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "projects": [asdict(m) for m in sorted(registry.values(), key=lambda m: m.name)],
    }
    _REGISTRY_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


_REGISTRY: dict[str, ProjectMeta] | None = None
_INDEXES: dict[str, WiringIndex] = {}


def _registry() -> dict[str, ProjectMeta]:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _load_registry()
        _seed_default_from_env()
    return _REGISTRY


def _seed_default_from_env() -> None:
    """If MAGENTO_ROOT is set, ensure the default project is registered/updated."""
    assert _REGISTRY is not None
    root_env = os.environ.get("MAGENTO_ROOT", "").strip()
    if not root_env:
        return
    try:
        root, code = resolve_code_root()
    except RuntimeError:
        return
    name = default_project_name()
    existing = _REGISTRY.get(name)
    root_s, code_s = str(root), str(code)
    if existing and existing.root == root_s and existing.code_path == code_s:
        return
    _REGISTRY[name] = ProjectMeta(
        name=name,
        root=root_s,
        code_path=code_s,
        updated_at=time.time(),
    )
    _save_registry(_REGISTRY)


def list_project_metas() -> list[dict[str, Any]]:
    reg = _registry()
    rows: list[dict[str, Any]] = []
    for meta in sorted(reg.values(), key=lambda m: m.name):
        idx = _INDEXES.get(meta.name)
        rows.append(
            {
                "name": meta.name,
                "root": meta.root,
                "code_path": meta.code_path,
                "updated_at": meta.updated_at,
                "loaded": idx is not None,
                "modules": len(idx.modules) if idx else None,
                "built_at": idx.built_at if idx else None,
                "is_default": meta.name == default_project_name(),
            }
        )
    return rows


def build_index(root: Path, code_path: Path, name: str) -> WiringIndex:
    idx = WiringIndex(name=name, root=root, code_path=code_path)

    modules = sorted(
        p.name
        for p in code_path.iterdir()
        if p.is_dir() and not p.name.startswith(".") and (p / "etc").is_dir()
    )
    idx.modules = modules

    for module in modules:
        etc = code_path / module / "etc"
        for path in sorted(etc.rglob("di.xml")):
            area = area_from_path(path, etc)
            parsed = parse_di(path, module, area)
            idx.preferences.extend(parsed["preferences"])
            idx.plugins.extend(parsed["plugins"])
            idx.virtual_types.extend(parsed["virtualTypes"])

        for path in sorted(etc.rglob("events.xml")):
            area = area_from_path(path, etc)
            idx.observers.extend(parse_events(path, module, area))

        for path in sorted(etc.rglob("webapi.xml")):
            idx.webapi.extend(parse_webapi(path, module))

        for path in sorted(etc.rglob("routes.xml")):
            area = area_from_path(path, etc)
            idx.routes.extend(parse_routes(path, module, area))

    idx.built_at = time.time()
    return idx


def upsert_and_build(name: str, root: str | Path, code_path: str | Path | None = None) -> WiringIndex:
    name = sanitize_project_name(name)
    root_p, code_p = resolve_paths(root, str(code_path) if code_path is not None else None)
    reg = _registry()
    reg[name] = ProjectMeta(
        name=name,
        root=str(root_p),
        code_path=str(code_p),
        updated_at=time.time(),
    )
    _save_registry(reg)
    idx = build_index(root_p, code_p, name)
    _INDEXES[name] = idx
    return idx


def delete_project(name: str) -> dict[str, Any]:
    name = name.strip()
    reg = _registry()
    if name not in reg and name not in _INDEXES:
        raise RuntimeError(f"Unknown project: {name}. Use list_projects.")
    removed = reg.pop(name, None)
    _INDEXES.pop(name, None)
    _save_registry(reg)
    return {
        "deleted": name,
        "was_registered": removed is not None,
        "remaining": sorted(reg.keys()),
    }


def get_index(project: str | None = None, *, force: bool = False) -> WiringIndex:
    reg = _registry()
    name = (project or default_project_name()).strip()
    if not name:
        name = default_project_name()

    if not force and name in _INDEXES:
        return _INDEXES[name]

    meta = reg.get(name)
    if meta is None:
        if project is None and os.environ.get("MAGENTO_ROOT", "").strip():
            # Env seed should have registered default; retry once after re-seed.
            _seed_default_from_env()
            meta = reg.get(name)
        if meta is None:
            known = ", ".join(sorted(reg.keys())) or "(none)"
            raise RuntimeError(
                f"Unknown project: {name}. Known: {known}. "
                "Use list_projects or refresh_index(root=..., name=...)."
            )

    root_p, code_p = resolve_paths(meta.root, meta.code_path)
    # Keep registry absolute paths fresh if relative were stored historically.
    if str(root_p) != meta.root or str(code_p) != meta.code_path:
        meta.root = str(root_p)
        meta.code_path = str(code_p)
        meta.updated_at = time.time()
        _save_registry(reg)

    idx = build_index(root_p, code_p, name)
    _INDEXES[name] = idx
    return idx


def refresh_index(
    *,
    project: str | None = None,
    root: str | None = None,
    code_path: str | None = None,
    name: str | None = None,
) -> WiringIndex:
    """Rebuild / upsert per plan rules; no args → rebuild default."""
    if root:
        proj_name = sanitize_project_name(name or project or suggest_name_from_root(Path(root)))
        return upsert_and_build(proj_name, root, code_path)

    target = (project or name or "").strip()
    if target:
        reg = _registry()
        if target not in reg:
            known = ", ".join(sorted(reg.keys())) or "(none)"
            raise RuntimeError(f"Unknown project: {target}. Known: {known}. Hint: list_projects")
        return get_index(target, force=True)

    return get_index(None, force=True)


def filter_module(rows: list[dict[str, Any]], module: str | None) -> list[dict[str, Any]]:
    if not module:
        return rows
    needle = module.strip()
    if needle.startswith("Aheadworks_"):
        needle = needle[len("Aheadworks_") :]
    elif needle.startswith("Magento_"):
        needle = needle[len("Magento_") :]
    return [r for r in rows if r.get("module") == needle]


def contains_ci(hay: str, needle: str) -> bool:
    return needle.lower() in hay.lower()
