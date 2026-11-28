"""Architectural zero-knowledge guardrails for ``modules/parts_manager/libs/engine/``.

Verifies that the geometry/catalog engine library contains strictly generic,
brand-agnostic and part-category-agnostic Python files and AST class definitions.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_LIB_DIR = REPO_ROOT / "modules" / "parts_manager" / "libs" / "engine"

FORBIDDEN_FILENAME_TOKENS: tuple[str, ...] = (
    "carrera",
    "scalextric",
    "tomy",
    "afx",
    "policar",
    "ninco",
    "straight",
    "curve",
    "chicane",
    "special",
)

FORBIDDEN_CLASS_TOKENS: tuple[str, ...] = (
    "carrera",
    "scalextric",
    "tomy",
    "afx",
    "policar",
    "ninco",
    "straight",
    "chicane",
    "special",
)

REQUIRED_GENERIC_ENGINE_FILES: tuple[str, ...] = (
    "models.py",
    "geometry.py",
    "graph.py",
    "snapping.py",
    "loader.py",
)


def _load_engine_submodule(name: str):
    mod_name = f"_test_engine_lib_{name}"
    existing = sys.modules.get(mod_name)
    if existing is not None:
        return existing
    file_path = ENGINE_LIB_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(mod_name, file_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def test_engine_library_has_no_brand_or_category_filenames() -> None:
    """No Python file under ``libs/engine/`` may be named after a brand or part category."""
    assert ENGINE_LIB_DIR.is_dir()
    py_files = sorted(ENGINE_LIB_DIR.rglob("*.py"))
    assert py_files

    violations: list[str] = []
    for py_file in py_files:
        stem_lower = py_file.stem.lower()
        for token in FORBIDDEN_FILENAME_TOKENS:
            if token in stem_lower:
                violations.append(
                    f"{py_file.relative_to(REPO_ROOT)} contains forbidden token {token!r}"
                )

    assert violations == [], "Hardcoded engine filenames detected:\n" + "\n".join(violations)


def test_engine_library_has_no_brand_or_category_classes() -> None:
    """No AST ``class`` under ``libs/engine/`` may be named after a brand or part category."""
    violations: list[str] = []
    for py_file in sorted(ENGINE_LIB_DIR.rglob("*.py")):
        rel_path = py_file.relative_to(REPO_ROOT)
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(rel_path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            cls_lower = node.name.lower()
            for token in FORBIDDEN_CLASS_TOKENS:
                if token in cls_lower:
                    violations.append(
                        f"{rel_path}:{node.lineno} class {node.name} contains {token!r}"
                    )

    assert violations == [], "Hardcoded engine class definitions detected:\n" + "\n".join(
        violations
    )


def test_required_generic_engine_modules_exist_and_function(tmp_path: Path) -> None:
    """Required generic Spec v2.5 engine modules exist and operate without brand coupling."""
    for filename in REQUIRED_GENERIC_ENGINE_FILES:
        assert (ENGINE_LIB_DIR / filename).is_file(), f"Missing generic module {filename}"

    models_mod = _load_engine_submodule("models")
    geom_mod = _load_engine_submodule("geometry")
    graph_mod = _load_engine_submodule("graph")
    snap_mod = _load_engine_submodule("snapping")
    loader_mod = _load_engine_submodule("loader")

    # Models smoke check
    brand = models_mod.Brand.from_dict(
        {"schema_version": "2.5", "brand_id": "acme", "name": "Acme Track"},
        origin="user",
    )
    assert brand.brand_id == "acme"
    assert brand.origin == "user"

    # Geometry smoke check
    line = geom_mod.LineGeometry(geom_mod.Point2D(0.0, 0.0), geom_mod.Point2D(0.0, 100.0))
    assert line.length_mm() == 100.0

    # Graph BFS/DFS & loop smoke check
    topo = graph_mod.TrackTopologyGraph()
    topo.connect("p1", "PORT_B", "p2", "PORT_A")
    topo.connect("p2", "PORT_B", "p1", "PORT_A")
    assert topo.bfs_connected_component("p1") == ["p1", "p2"]
    assert topo.dfs_traversal("p1") == ["p1", "p2"]
    assert topo.is_closed_loop("p1") is True

    # Snapping smoke check
    alignment = snap_mod.compute_terminal_transform(
        local_terminal_pos=(0.0, 0.0),
        local_port_normal=(0.0, -1.0),
        target_world_terminal_pos=(10.0, 20.0),
        target_world_normal=(0.0, 1.0),
    )
    assert alignment.residual_mm < 1e-6
    assert alignment.transform.x == 10.0
    assert alignment.transform.y == 20.0

    # Loader smoke check
    (tmp_path / "brands").mkdir()
    (tmp_path / "brands" / "acme.json").write_text(
        '{"schema_version": "2.5", "brand_id": "acme", "name": "Acme"}',
        encoding="utf-8",
    )
    loader = loader_mod.CatalogLoader()
    scanned = loader.scan(tmp_path)
    assert len(scanned.brands) == 1
    assert scanned.errors == []
