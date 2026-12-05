"""Automated audit tests for all built-in module.json manifests under modules/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from moduslot.core.resolver import (
    DependencyResolver,
    is_strict_semver,
    parse_dependency_spec,
    parse_version,
)
from moduslot.modules.loader import WORKSPACE_MODULES_DIR, ModuleManager

_MANIFEST_PATHS = sorted(WORKSPACE_MODULES_DIR.glob("*/module.json"))


def _load_all_builtin_manifests() -> list[tuple[Path, dict[str, Any]]]:
    manifests: list[tuple[Path, dict[str, Any]]] = []
    for path in _MANIFEST_PATHS:
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(raw, dict), f"{path} must be a JSON object"
        manifests.append((path, raw))
    return manifests


def test_builtin_manifests_present() -> None:
    """Repository contains built-in module manifests under modules/."""
    assert len(_MANIFEST_PATHS) >= 7
    ids = {json.loads(p.read_text(encoding="utf-8"))["id"] for p in _MANIFEST_PATHS}
    assert {
        "dashboard",
        "parts_manager",
        "spaces",
        "track_designer",
        "sketcher",
        "inventory",
        "scalextric_arc_pro",
    }.issubset(ids)


def test_builtin_manifests_valid_semver_and_dict_dependencies() -> None:
    """Every built-in module.json has strict SemVer version and dict[str, str] constraints."""
    for path, manifest in _load_all_builtin_manifests():
        version = manifest.get("version")
        assert isinstance(version, str), f"{path} missing string 'version'"
        assert is_strict_semver(version), f"{path} version {version!r} is not strict SemVer"
        parse_version(version)

        assert "dependencies" in manifest, f"{path} missing 'dependencies' field"
        deps = manifest["dependencies"]
        assert isinstance(deps, dict), (
            f"{path} must use canonical SemVer dict for 'dependencies', got {type(deps).__name__}"
        )
        for dep_id, constraint in deps.items():
            assert isinstance(dep_id, str) and dep_id.strip(), f"{path} has invalid dep ID"
            assert isinstance(constraint, str) and constraint.strip(), (
                f"{path} dependency {dep_id!r} must have a non-empty SemVer specifier"
            )
            parse_dependency_spec(f"{dep_id} {constraint}")

        if "soft_dependencies" in manifest:
            soft_deps = manifest["soft_dependencies"]
            assert isinstance(soft_deps, dict), (
                f"{path} must use canonical SemVer dict for 'soft_dependencies'"
            )
            for dep_id, constraint in soft_deps.items():
                assert isinstance(dep_id, str) and dep_id.strip()
                assert isinstance(constraint, str) and constraint.strip()
                parse_dependency_spec(f"{dep_id} {constraint}")

        assert "optional_dependencies" not in manifest, (
            f"{path} should use canonical 'soft_dependencies' instead of 'optional_dependencies'"
        )


def test_builtin_manifests_resolve_cleanly_in_topological_order() -> None:
    """DependencyResolver resolves all built-in modules with zero failures."""
    manifests = [manifest for _, manifest in _load_all_builtin_manifests()]
    resolver = DependencyResolver()
    load_order, failed = resolver.resolve_dependencies(manifests)

    assert failed == []
    expected_ids = {m["id"] for m in manifests}
    assert set(load_order) == expected_ids

    assert load_order.index("parts_manager") < load_order.index("track_designer")
    assert load_order.index("spaces") < load_order.index("track_designer")
    assert load_order.index("parts_manager") < load_order.index("sketcher")
    assert load_order.index("spaces") < load_order.index("sketcher")
    assert load_order.index("parts_manager") < load_order.index("inventory")


def test_builtin_manifests_have_zero_legacy_branding() -> None:
    """Zero legacy brand strings appear anywhere in built-in module.json files."""
    legacy_brand = "slot" + "forge"
    for path in _MANIFEST_PATHS:
        content = path.read_text(encoding="utf-8")
        assert legacy_brand not in content.lower(), f"Legacy branding found in {path}"


def test_module_manager_discovers_builtin_manifests_with_semver_metadata(
    isolated_runtime_root: Path,
) -> None:
    """ModuleManager parses all built-in manifests exposing dict dependencies and api_version."""
    del isolated_runtime_root
    manager = ModuleManager(search_dirs=[WORKSPACE_MODULES_DIR])
    discovered = manager.discover_modules()
    by_id = {meta.id: meta for meta in discovered}

    assert "track_designer" in by_id
    td = by_id["track_designer"]
    assert td.version == "1.0.0"
    assert td.api_version == "1.0.0"
    assert td.dependencies == {"parts_manager": "^1.0.0"}
    assert td.soft_dependencies == {"spaces": "^1.0.0"}

    assert by_id["sketcher"].dependencies == {"parts_manager": "^1.0.0", "spaces": "^1.0.0"}
    assert by_id["inventory"].dependencies == {"parts_manager": "^1.0.0"}
    assert by_id["dashboard"].dependencies == {}
    assert by_id["parts_manager"].dependencies == {}
    assert by_id["spaces"].dependencies == {}
    assert by_id["scalextric_arc_pro"].dependencies == {}
