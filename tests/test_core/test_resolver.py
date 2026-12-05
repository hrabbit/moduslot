"""Unit tests for moduslot.core.resolver (SemVer DependencyResolver)."""

from __future__ import annotations

from typing import Any

import pytest

from moduslot.core.resolver import (
    DependencyResolver,
    is_strict_semver,
    normalize_dependency_map,
    parse_dependency_spec,
    parse_version,
    version_satisfies,
)


def test_parse_version_and_specifiers() -> None:
    """SemVer parsing and range/caret/tilde/compatible specifiers evaluate accurately."""
    assert parse_version("1") == (1, 0, 0)
    assert parse_version("1.2") == (1, 2, 0)
    assert parse_version("1.2.3") == (1, 2, 3)

    # Compound ranges
    assert version_satisfies("1.5.0", ">=1.0.0, <2.0.0") is True
    assert version_satisfies("2.0.0", ">=1.0.0, <2.0.0") is False
    assert version_satisfies("0.9.9", ">=1.0.0, <2.0.0") is False

    # Basic operators & wildcards
    assert version_satisfies("1.2.3", "==1.2.3") is True
    assert version_satisfies("1.2.3", "1.2.3") is True
    assert version_satisfies("1.2.3", "!=1.2.4") is True
    assert version_satisfies("1.2.3", "<=1.2.3") is True
    assert version_satisfies("1.2.4", ">1.2.3") is True
    assert version_satisfies("1.2.2", "<1.2.3") is True
    assert version_satisfies("9.9.9", "*") is True
    assert version_satisfies("9.9.9", "") is True
    assert version_satisfies("9.9.9", " , ") is True

    # Caret ^ semantics
    assert version_satisfies("1.9.9", "^1.2.3") is True
    assert version_satisfies("2.0.0", "^1.2.3") is False
    assert version_satisfies("1.2.2", "^1.2.3") is False
    assert version_satisfies("0.2.9", "^0.2.3") is True
    assert version_satisfies("0.3.0", "^0.2.3") is False
    assert version_satisfies("0.0.3", "^0.0.3") is True
    assert version_satisfies("0.0.4", "^0.0.3") is False

    # Tilde ~ semantics
    assert version_satisfies("1.2.9", "~1.2.3") is True
    assert version_satisfies("1.3.0", "~1.2.3") is False
    assert version_satisfies("1.2.5", "~1.2") is True
    assert version_satisfies("1.9.9", "~1") is True
    assert version_satisfies("2.0.0", "~1") is False

    # PEP 440 compatible release ~= semantics
    assert version_satisfies("1.2.9", "~=1.2.3") is True
    assert version_satisfies("1.3.0", "~=1.2.3") is False
    assert version_satisfies("1.9.0", "~=1.2") is True
    assert version_satisfies("2.0.0", "~=1.2") is False


def test_invalid_versions_and_specs_raise() -> None:
    """Malformed version strings and dependency specifiers raise ValueError."""
    with pytest.raises(ValueError, match="Invalid SemVer"):
        parse_version("1.2.alpha")
    with pytest.raises(ValueError, match="Invalid SemVer"):
        parse_version("01.2.3")
    with pytest.raises(ValueError, match="Invalid dependency specifier"):
        parse_dependency_spec("   ")
    with pytest.raises(ValueError, match="Invalid dependency specifier"):
        parse_dependency_spec("mod_a , , ")
    with pytest.raises(ValueError, match="Invalid SemVer"):
        parse_dependency_spec("mod_a >=not_a_ver")


def test_linear_dependency_chain() -> None:
    """Linear dependency chain A -> B -> C resolves in order [C, B, A]."""
    manifests = [
        {"id": "mod_a", "version": "1.0.0", "dependencies": ["mod_b>=1.0.0"]},
        {"id": "mod_b", "version": "1.2.0", "dependencies": ["mod_c ^2.0.0"]},
        {"id": "mod_c", "version": "2.3.1", "dependencies": []},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert failed == []
    assert order == ["mod_c", "mod_b", "mod_a"]


def test_diamond_and_branching_dependency_graph() -> None:
    """Diamond graph (app -> left, right; left -> core; right -> core) sorts topologically."""
    manifests = [
        {
            "id": "app",
            "version": "1.0.0",
            "dependencies": {"left": ">=1.0.0, <2.0.0", "right": "~1.1.0"},
        },
        {"id": "left", "version": "1.4.0", "dependencies": ["core>=1.0.0"]},
        {"id": "right", "version": "1.1.5", "dependencies": ["core>=1.0.0, <2.0.0"]},
        {"id": "core", "version": "1.2.0"},
        {"id": "standalone", "version": "0.1.0"},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert failed == []
    assert set(order) == {"app", "left", "right", "core", "standalone"}
    assert order.index("core") < order.index("left")
    assert order.index("core") < order.index("right")
    assert order.index("left") < order.index("app")
    assert order.index("right") < order.index("app")


def test_cycle_detection_and_isolation() -> None:
    """Circular dependencies (A -> B -> A) are detected and isolated from valid modules."""
    manifests = [
        {"id": "cycle_a", "version": "1.0.0", "dependencies": ["cycle_b"]},
        {"id": "cycle_b", "version": "1.0.0", "dependencies": ["cycle_a"]},
        {"id": "downstream", "version": "1.0.0", "dependencies": ["cycle_a"]},
        {"id": "healthy", "version": "1.0.0"},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert order == ["healthy"]
    assert any("Circular dependency" in msg for msg in failed)
    assert any("downstream" in msg for msg in failed)


def test_incompatible_version_and_transitive_failure() -> None:
    """Incompatible versions reject the dependent and any transitive dependents."""
    manifests = [
        {"id": "base", "version": "2.0.0"},
        {"id": "mid", "version": "1.0.0", "dependencies": ["base>=1.0.0, <2.0.0"]},
        {"id": "top", "version": "1.0.0", "dependencies": ["mid"]},
        {"id": "ok_mod", "version": "1.0.0", "dependencies": ["base>=2.0.0"]},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert order == ["base", "ok_mod"]
    assert any("does not satisfy" in msg and "mid" in msg for msg in failed)
    assert any("top" in msg for msg in failed)


def test_optional_vs_required_dependencies() -> None:
    """Missing or incompatible optional dependencies do not fail resolution, unlike required."""
    manifests = [
        {
            "id": "with_missing_opt",
            "version": "1.0.0",
            "optional_dependencies": ["nonexistent>=1.0.0"],
        },
        {
            "id": "with_present_opt",
            "version": "1.0.0",
            "optional_dependencies": ["helper>=1.0.0"],
        },
        {
            "id": "with_incompat_opt",
            "version": "1.0.0",
            "optional_dependencies": ["helper>=9.0.0"],
        },
        {"id": "helper", "version": "1.2.0"},
        {"id": "missing_req", "version": "1.0.0", "dependencies": ["ghost"]},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert "with_missing_opt" in order
    assert "with_present_opt" in order
    assert "with_incompat_opt" in order
    assert "helper" in order
    assert "missing_req" not in order
    assert order.index("helper") < order.index("with_present_opt")
    assert len(failed) == 1
    assert "Missing required dependency 'ghost'" in failed[0]


def test_malformed_manifests_reported_without_crashing() -> None:
    """Non-dict, missing id/version, and invalid dependency types are reported cleanly."""
    manifests: list[Any] = [
        "not-a-dict",
        {"version": "1.0.0"},
        {"id": "no_ver"},
        {"id": "bad_ver", "version": "abc"},
        {"id": "bad_dep_list", "version": "1.0.0", "dependencies": [123]},
        {"id": "bad_dep_dict", "version": "1.0.0", "dependencies": {"x": 42}},
        {"id": "bad_dep_type", "version": "1.0.0", "dependencies": 99},
        {"id": "good", "version": "1.0.0"},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert order == ["good"]
    assert len(failed) == 7


def test_track_designer_depends_on_parts_manager_topological_order() -> None:
    """track_designer requires parts_manager>=1.0.0 and sorts strictly after it."""
    manifests = [
        {"id": "track_designer", "version": "1.0.0", "dependencies": ["parts_manager>=1.0.0"]},
        {"id": "parts_manager", "version": "1.0.0", "dependencies": []},
        {"id": "dashboard", "version": "1.0.0", "dependencies": []},
    ]
    resolver = DependencyResolver()
    order, failed = resolver.resolve_dependencies(manifests)

    assert failed == []
    assert order.index("parts_manager") < order.index("track_designer")


def test_semver_caret_tilde_and_prerelease_enforcement() -> None:
    """Caret ^1.0.0, tilde ~1.2.0, and SemVer pre-release/build metadata validate accurately."""
    assert version_satisfies("1.0.0", "^1.0.0") is True
    assert version_satisfies("1.4.2", "^1.0.0") is True
    assert version_satisfies("2.0.0", "^1.0.0") is False
    assert version_satisfies("0.9.0", "^1.0.0") is False

    assert version_satisfies("1.2.5", "~1.2.0") is True
    assert version_satisfies("1.3.0", "~1.2.0") is False

    assert parse_version("1.0.0-alpha.1") == (1, 0, 0)
    assert parse_version("1.2.3-rc.2+build.42") == (1, 2, 3)
    assert is_strict_semver("1.0.0") is True
    assert is_strict_semver("1.0.0-beta.1+exp.sha") is True
    assert is_strict_semver("1.0") is False
    assert is_strict_semver("invalid") is False


def test_soft_dependencies_dict_and_incompatible_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Incompatible or failing soft_dependencies log warnings without blocking parent module."""
    manifests = [
        {"id": "spaces", "version": "2.0.0", "dependencies": {}},
        {"id": "parts_manager", "version": "1.2.0", "dependencies": {}},
        {
            "id": "track_designer",
            "version": "1.0.0",
            "dependencies": {"parts_manager": "^1.0.0"},
            "soft_dependencies": {"spaces": "^1.0.0"},
        },
        {
            "id": "broken_dep",
            "version": "1.0.0",
            "dependencies": {"missing_core": "^1.0.0"},
        },
        {
            "id": "resilient_mod",
            "version": "1.0.0",
            "dependencies": {},
            "soft_dependencies": {"broken_dep": "^1.0.0", "absent_mod": "^1.0.0"},
        },
    ]
    resolver = DependencyResolver()
    with caplog.at_level("WARNING", logger="moduslot.core.resolver"):
        order, failed = resolver.resolve_dependencies(manifests)

    assert "track_designer" in order
    assert "resilient_mod" in order
    assert order.index("parts_manager") < order.index("track_designer")
    assert len(failed) == 1
    assert "broken_dep" in failed[0]
    assert any(
        "Soft dependency 'spaces' version 2.0.0 does not satisfy '^1.0.0'" in rec.message
        for rec in caplog.records
    )
    assert any(
        "Soft dependency 'broken_dep' failed resolution for module 'resilient_mod'" in rec.message
        for rec in caplog.records
    )


def test_legacy_list_syntax_emits_deprecation_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Legacy list dependency syntax logs a deprecation warning and treats bare IDs as '*'."""
    manifests = [
        {"id": "parts_manager", "version": "1.0.0", "dependencies": {}},
        {"id": "legacy_mod", "version": "1.0.0", "dependencies": ["parts_manager"]},
    ]
    resolver = DependencyResolver()
    with caplog.at_level("WARNING", logger="moduslot.core.resolver"):
        order, failed = resolver.resolve_dependencies(manifests)

    assert failed == []
    assert order == ["parts_manager", "legacy_mod"]
    assert any(
        "Module 'legacy_mod' uses unversioned list syntax for dependencies; migrate to SemVer dict."
        in rec.message
        for rec in caplog.records
    )
    assert normalize_dependency_map(["parts_manager"]) == {"parts_manager": "*"}
