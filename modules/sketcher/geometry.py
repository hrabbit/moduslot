"""Multi-scale track system geometry calibration and space boundary evaluation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SystemGeometryProfile:
    """Resolved physical geometry parameters for an active track system."""

    system_id: str
    brand_name: str
    system_name: str
    min_curve_radius_mm: float
    min_curve_label: str
    roadbed_width_mm: float
    curve_radii_mm: tuple[float, ...]
    straight_lengths_mm: tuple[float, ...]
    default_curve_radius_mm: float


def bbox_extents(points: Sequence[tuple[float, float]]) -> tuple[float, float, float, float]:
    """Return ``(min_x, min_y, max_x, max_y)`` bounding box of ``points`` in millimeters."""
    if not points:
        return (0.0, 0.0, 0.0, 0.0)
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def bbox_center(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Return the bounding-box center ``((min_x+max_x)/2, (min_y+max_y)/2)`` in millimeters."""
    if not points:
        return (0.0, 0.0)
    min_x, min_y, max_x, max_y = bbox_extents(points)
    return (0.5 * (min_x + max_x), 0.5 * (min_y + max_y))


def stroke_exceeds_space_bounds(
    sketch_points: Sequence[tuple[float, float]],
    space_bounds: tuple[float, float, float, float] | None,
    margin_mm: float = 1.0,
) -> bool:
    """Return True strictly when ``sketch_points`` physically protrude outside ``space_bounds``."""
    if not sketch_points or space_bounds is None:
        return False
    s_min_x, s_min_y, s_max_x, s_max_y = bbox_extents(sketch_points)
    b_min_x, b_min_y, b_max_x, b_max_y = space_bounds
    return (
        s_min_x < b_min_x - margin_mm
        or s_min_y < b_min_y - margin_mm
        or s_max_x > b_max_x + margin_mm
        or s_max_y > b_max_y + margin_mm
    )


def _format_min_radius_label(min_radius_mm: float, min_curve_name: str, system_id: str) -> str:
    """Build a human-friendly, system-authentic minimum curve radius label."""
    sid = system_id.strip().lower()
    if "afx" in sid or "ho" in sid:
        # AFX curves are named by outer/nominal inch radius (e.g., 6", 9")
        for token in ('6"', '9"', '12"', '15"', '18"'):
            if token in min_curve_name:
                return f"{token} ({round(min_radius_mm)} mm)"
        inches = round(min_radius_mm / 25.4)
        return f'{inches}" ({round(min_radius_mm)} mm)'
    for token in ("R1", "R2", "R3", "R4"):
        if token in min_curve_name:
            return f"{token} ({round(min_radius_mm)} mm)"
    return f"{round(min_radius_mm)} mm"


def resolve_system_geometry(
    system_id: str,
    specs: Sequence[Any],
    parts_engine: Any = None,
) -> SystemGeometryProfile:
    """Extract multi-scale geometry parameters from catalog specs and ``parts_engine``."""
    resolved_system_id = (
        str(getattr(specs[0], "system_id", "") or system_id) if specs else system_id
    )
    brand_name = str(getattr(specs[0], "brand", "") or "").strip() if specs else ""
    system_name = resolved_system_id

    if parts_engine is not None and hasattr(parts_engine, "get_system"):
        sys_meta = parts_engine.get_system(resolved_system_id)
        if isinstance(sys_meta, dict):
            system_name = str(sys_meta.get("name") or system_name)
            if not brand_name:
                brand_id = str(sys_meta.get("brand_id") or "")
                if brand_id and hasattr(parts_engine, "get_brand"):
                    brand_meta = parts_engine.get_brand(brand_id)
                    if isinstance(brand_meta, dict):
                        brand_name = str(brand_meta.get("name") or brand_id)

    if not brand_name:
        brand_name = resolved_system_id

    curve_specs = [
        s for s in specs if not getattr(s, "is_straight", True) and getattr(s, "radius_mm", None)
    ]
    straight_specs = [s for s in specs if getattr(s, "is_straight", False)]

    curve_radii = tuple(sorted({round(float(c.radius_mm), 2) for c in curve_specs}))
    straight_lengths = tuple(sorted({round(float(s.length_mm), 2) for s in straight_specs}))

    min_radius_mm: float | None = None
    if parts_engine is not None and hasattr(parts_engine, "get_system_min_curve_radius"):
        min_radius_mm = parts_engine.get_system_min_curve_radius(resolved_system_id)
    if min_radius_mm is None and curve_radii:
        min_radius_mm = curve_radii[0]
    if min_radius_mm is None:
        min_radius_mm = 100.0

    roadbed_width_mm: float | None = None
    if parts_engine is not None and hasattr(parts_engine, "get_system_roadbed_width"):
        roadbed_width_mm = parts_engine.get_system_roadbed_width(resolved_system_id)
    if roadbed_width_mm is None and specs:
        widths = sorted(float(s.width_mm) for s in specs if float(s.width_mm) > 1.0)
        if widths:
            roadbed_width_mm = widths[len(widths) // 2]
    if roadbed_width_mm is None:
        roadbed_width_mm = 100.0

    min_curve_name = ""
    if curve_specs:
        min_curve_spec = min(curve_specs, key=lambda c: float(c.radius_mm))
        min_curve_name = str(getattr(min_curve_spec, "name", "") or "")

    min_curve_label = _format_min_radius_label(min_radius_mm, min_curve_name, resolved_system_id)
    default_curve_radius_mm = curve_radii[len(curve_radii) // 2] if curve_radii else min_radius_mm

    return SystemGeometryProfile(
        system_id=resolved_system_id,
        brand_name=brand_name,
        system_name=system_name,
        min_curve_radius_mm=float(min_radius_mm),
        min_curve_label=min_curve_label,
        roadbed_width_mm=float(roadbed_width_mm),
        curve_radii_mm=curve_radii,
        straight_lengths_mm=straight_lengths,
        default_curve_radius_mm=float(default_curve_radius_mm),
    )


def build_conformance_notice(
    exceeds_space: bool,
    too_tight: bool,
    profile: SystemGeometryProfile,
) -> str | None:
    """Build a dynamic, system-aware conformance notice string (zero hardcoded R1 leaks)."""
    if not exceeds_space and not too_tight:
        return None
    if exceeds_space and too_tight:
        return (
            "⚠️ Drawn circuit exceeds table boundaries and turns are tighter than the "
            f"system minimum radius ({profile.min_curve_label} for {profile.brand_name}). "
            "Adjusting scale to fit space."
        )
    if exceeds_space:
        return "⚠️ Drawn circuit exceeds table boundaries. Adjusting scale to fit space."
    return (
        "⚠️ Turns are tighter than the system minimum radius "
        f"({profile.min_curve_label} for {profile.brand_name})."
    )
