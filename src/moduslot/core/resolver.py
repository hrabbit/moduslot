"""Semantic Versioning (SemVer) dependency resolver with topological sorting and cycle detection."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from moduslot.core.logger import get_logger

_logger = get_logger("core.resolver")

_VERSION_RE = re.compile(
    r"^(?P<major>0|[1-9]\d*)"
    r"(?:\.(?P<minor>0|[1-9]\d*))?"
    r"(?:\.(?P<patch>0|[1-9]\d*))?"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_STRICT_SEMVER_RE = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+(?P<build>[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_CLAUSE_RE = re.compile(r"^(>=|<=|==|!=|~=|>|<|\^|~)?\s*(.+)$")
_DEP_SPEC_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*(.*)$")


def is_strict_semver(version_str: str) -> bool:
    """Return True if ``version_str`` is a full ``MAJOR.MINOR.PATCH`` SemVer string."""
    return _STRICT_SEMVER_RE.match(version_str.strip()) is not None


def parse_version(version_str: str) -> tuple[int, int, int]:
    """Parse a SemVer string (``X``, ``X.Y``, or ``X.Y.Z``) into ``(major, minor, patch)``."""
    cleaned = version_str.strip()
    match = _VERSION_RE.match(cleaned)
    if match is None:
        msg = f"Invalid SemVer version string: {version_str!r}"
        raise ValueError(msg)
    major = int(match.group("major"))
    minor = int(match.group("minor")) if match.group("minor") is not None else 0
    patch = int(match.group("patch")) if match.group("patch") is not None else 0
    return (major, minor, patch)


def _count_version_parts(version_str: str) -> int:
    """Return how many numeric dot-separated components ``version_str`` specifies (1..3)."""
    return len(version_str.strip().split("."))


def _satisfies_single_clause(actual: tuple[int, int, int], clause: str) -> bool:
    """Evaluate a single version constraint clause against ``actual``."""
    cleaned = clause.strip()
    if not cleaned or cleaned == "*":
        return True

    match = _CLAUSE_RE.match(cleaned)
    if match is None:
        msg = f"Invalid version constraint clause: {clause!r}"
        raise ValueError(msg)

    operator = match.group(1) or "=="
    raw_target = match.group(2).strip()
    target = parse_version(raw_target)

    if operator == "==":
        return actual == target
    if operator == "!=":
        return actual != target
    if operator == ">=":
        return actual >= target
    if operator == "<=":
        return actual <= target
    if operator == ">":
        return actual > target
    if operator == "<":
        return actual < target
    if operator == "^":
        major, minor, patch = target
        if major > 0:
            upper = (major + 1, 0, 0)
        elif minor > 0:
            upper = (0, minor + 1, 0)
        else:
            upper = (0, 0, patch + 1)
        return target <= actual < upper
    if operator == "~":
        parts = _count_version_parts(raw_target)
        major, minor, _ = target
        upper = (major + 1, 0, 0) if parts == 1 else (major, minor + 1, 0)
        return target <= actual < upper
    if operator == "~=":
        parts = _count_version_parts(raw_target)
        major, minor, _ = target
        upper = (major + 1, 0, 0) if parts <= 2 else (major, minor + 1, 0)
        return target <= actual < upper

    msg = f"Unsupported version operator: {operator!r}"
    raise ValueError(msg)


def version_satisfies(actual: str, specifier: str) -> bool:
    """Return True if ``actual`` satisfies all comma-separated clauses in ``specifier``."""
    actual_ver = parse_version(actual)
    cleaned = specifier.strip()
    if not cleaned or cleaned == "*":
        return True

    clauses = [part.strip() for part in cleaned.split(",") if part.strip()]
    if not clauses:
        return True
    return all(_satisfies_single_clause(actual_ver, clause) for clause in clauses)


def parse_dependency_spec(spec: str) -> tuple[str, str]:
    """Parse ``'mod_id>=1.0.0, <2.0.0'`` or ``'mod_id'`` into ``(module_id, specifier)``."""
    match = _DEP_SPEC_RE.match(spec)
    if match is None:
        msg = f"Invalid dependency specifier: {spec!r}"
        raise ValueError(msg)

    module_id = match.group(1)
    constraint = match.group(2).strip()
    if constraint:
        # Validate every clause eagerly so malformed specs raise ValueError immediately.
        clauses = [part.strip() for part in constraint.split(",") if part.strip()]
        if not clauses:
            msg = f"Invalid dependency specifier: {spec!r}"
            raise ValueError(msg)
        for clause in clauses:
            _satisfies_single_clause((0, 0, 0), clause)
    return module_id, constraint


@dataclass(frozen=True, slots=True)
class _DependencyEdge:
    target_id: str
    constraint: str
    optional: bool = False


@dataclass(slots=True)
class _ModuleNode:
    module_id: str
    version: str
    dependencies: list[_DependencyEdge]


def normalize_dependency_map(
    raw_deps: Any,
    *,
    module_id: str | None = None,
    field_name: str = "dependencies",
    warn_on_list: bool = False,
) -> dict[str, str]:
    """Normalize dict or legacy list dependency declarations into ``{module_id: semver_spec}``."""
    normalized: dict[str, str] = {}
    if raw_deps is None:
        return normalized
    if isinstance(raw_deps, dict):
        for dep_id, constraint in raw_deps.items():
            if not isinstance(dep_id, str) or not isinstance(constraint, str):
                msg = "Dependency mapping entries must be string module IDs and constraints."
                raise ValueError(msg)
            parsed_id, validated_constraint = parse_dependency_spec(
                f"{dep_id} {constraint}".strip()
            )
            normalized[parsed_id] = validated_constraint or "*"
        return normalized
    if isinstance(raw_deps, list):
        if warn_on_list and raw_deps and module_id:
            _logger.warning(
                "Module '%s' uses unversioned list syntax for %s; migrate to SemVer dict.",
                module_id,
                field_name,
            )
        for item in raw_deps:
            if not isinstance(item, str):
                msg = "Dependency list entries must be strings."
                raise ValueError(msg)
            dep_id, constraint = parse_dependency_spec(item)
            normalized[dep_id] = constraint or "*"
        return normalized

    msg = "Dependencies must be a list of strings or a mapping of module IDs to constraints."
    raise ValueError(msg)


def _extract_edges(
    raw_deps: Any,
    *,
    optional: bool,
    module_id: str,
    field_name: str,
) -> list[_DependencyEdge]:
    """Normalize manifest dependency declarations into ``_DependencyEdge`` items."""
    dep_map = normalize_dependency_map(
        raw_deps,
        module_id=module_id,
        field_name=field_name,
        warn_on_list=True,
    )
    return [
        _DependencyEdge(target_id=dep_id, constraint=constraint, optional=optional)
        for dep_id, constraint in dep_map.items()
    ]


class DependencyResolver:
    """Resolves module SemVer constraints, detects cycles, and computes topological load order."""

    def resolve_dependencies(
        self,
        manifests: list[dict[str, Any]],
    ) -> tuple[list[str], list[str]]:
        """Resolve module initialization order and report failures.

        Args:
            manifests: List of module manifest dictionaries containing ``id``, ``version``,
                and optional ``dependencies`` / ``optional_dependencies`` fields.

        Returns:
            A tuple ``(load_order, failed_modules)`` where ``load_order`` is a topologically
            sorted list of valid ``module_id`` values and ``failed_modules`` is a list of
            descriptive error strings for modules that could not be resolved.
        """
        nodes: dict[str, _ModuleNode] = {}
        failed_reasons: dict[str, str] = {}
        failed_messages: list[str] = []

        def record_failure(mod_id: str, reason: str) -> None:
            if mod_id not in failed_reasons:
                failed_reasons[mod_id] = reason
                failed_messages.append(reason)

        # Phase 1: Parse manifests and build node table.
        for index, manifest in enumerate(manifests):
            if not isinstance(manifest, dict):
                failed_messages.append(f"Manifest at index {index} is not a dictionary.")
                continue

            raw_id = manifest.get("id")
            if not isinstance(raw_id, str) or not raw_id.strip():
                failed_messages.append(f"Manifest at index {index} is missing a valid 'id'.")
                continue
            mod_id = raw_id.strip()

            raw_version = manifest.get("version")
            if not isinstance(raw_version, str) or not raw_version.strip():
                record_failure(mod_id, f"Module {mod_id!r} is missing a valid 'version'.")
                continue

            try:
                parse_version(raw_version)
                required_edges = _extract_edges(
                    manifest.get("dependencies"),
                    optional=False,
                    module_id=mod_id,
                    field_name="dependencies",
                )
                soft_edges = _extract_edges(
                    manifest.get("soft_dependencies"),
                    optional=True,
                    module_id=mod_id,
                    field_name="soft_dependencies",
                )
                optional_edges = _extract_edges(
                    manifest.get("optional_dependencies"),
                    optional=True,
                    module_id=mod_id,
                    field_name="optional_dependencies",
                )
            except ValueError as exc:
                record_failure(mod_id, f"Module {mod_id!r} has invalid metadata: {exc}")
                continue

            # Deduplicate soft/optional edges while preserving order.
            seen_optional: set[str] = set()
            merged_optional: list[_DependencyEdge] = []
            for edge in [*soft_edges, *optional_edges]:
                if edge.target_id not in seen_optional:
                    seen_optional.add(edge.target_id)
                    merged_optional.append(edge)

            nodes[mod_id] = _ModuleNode(
                module_id=mod_id,
                version=raw_version.strip(),
                dependencies=[*required_edges, *merged_optional],
            )

        # Phase 2: Validate direct dependency existence & version constraints.
        active_edges: dict[str, list[tuple[str, bool]]] = {}
        for mod_id, node in nodes.items():
            resolved_targets: list[tuple[str, bool]] = []
            valid = True
            for edge in node.dependencies:
                target_node = nodes.get(edge.target_id)
                if target_node is None:
                    if edge.optional:
                        continue
                    record_failure(
                        mod_id,
                        f"Missing required dependency {edge.target_id!r} for module {mod_id!r}.",
                    )
                    valid = False
                    break

                if edge.constraint and not version_satisfies(target_node.version, edge.constraint):
                    if edge.optional:
                        _logger.warning(
                            "Soft dependency '%s' version %s does not satisfy '%s' "
                            "required by '%s'; excluding soft integration.",
                            edge.target_id,
                            target_node.version,
                            edge.constraint,
                            mod_id,
                        )
                        continue
                    record_failure(
                        mod_id,
                        f"Dependency {edge.target_id!r} version {target_node.version} "
                        f"does not satisfy {edge.constraint!r} required by {mod_id!r}.",
                    )
                    valid = False
                    break

                resolved_targets.append((edge.target_id, edge.optional))

            if valid:
                active_edges[mod_id] = resolved_targets

        # Phase 3: DFS topological sort with cycle detection and failure propagation.
        load_order: list[str] = []
        state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
        path: list[str] = []

        def visit(mod_id: str) -> bool:
            """Visit ``mod_id`` and return True if it and all its dependencies succeed."""
            if mod_id in failed_reasons:
                return False
            current = state.get(mod_id, 0)
            if current == 2:
                return True
            if current == 1:
                cycle_start = path.index(mod_id)
                cycle_chain = " -> ".join([*path[cycle_start:], mod_id])
                for participant in path[cycle_start:]:
                    record_failure(
                        participant,
                        f"Circular dependency detected involving module {participant!r}: "
                        f"{cycle_chain}.",
                    )
                return False

            state[mod_id] = 1
            path.append(mod_id)

            all_deps_ok = True
            for dep_id, is_optional in active_edges.get(mod_id, []):
                if not visit(dep_id):
                    if is_optional:
                        _logger.warning(
                            "Soft dependency '%s' failed resolution for module '%s'; "
                            "continuing without soft integration.",
                            dep_id,
                            mod_id,
                        )
                        continue
                    all_deps_ok = False
                    if mod_id not in failed_reasons:
                        record_failure(
                            mod_id,
                            f"Dependency {dep_id!r} failed resolution for module {mod_id!r}.",
                        )

            path.pop()
            state[mod_id] = 2

            if not all_deps_ok or mod_id in failed_reasons:
                return False

            load_order.append(mod_id)
            return True

        for mod_id in nodes:
            if mod_id not in failed_reasons:
                visit(mod_id)

        return load_order, failed_messages
