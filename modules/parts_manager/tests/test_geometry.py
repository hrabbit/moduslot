"""Unit tests for modules.parts_manager.geometry primitive bridge."""

from __future__ import annotations

import math

import pytest

from modules.parts_manager import geometry


def test_geometry_exports_and_cached_loader() -> None:
    """Geometry bridge exposes primitive types and caches the loaded primitives module."""
    mod_a = geometry._load_primitives_module()
    mod_b = geometry._load_primitives_module()
    assert mod_a is mod_b

    for name in geometry.__all__:
        assert hasattr(geometry, name)


def test_line_and_arc_primitives_from_dict() -> None:
    """``geometry_from_dict`` constructs ``Line`` and ``Arc`` primitives accurately."""
    line = geometry.geometry_from_dict(
        {
            "type": "line",
            "p0": {"x": 0.0, "y": 0.0},
            "p1": {"x": 175.0, "y": 0.0},
        }
    )
    assert isinstance(line, geometry.Line)
    assert math.isclose(line.length_mm(), 175.0, rel_tol=1e-6)

    arc = geometry.geometry_from_dict(
        {
            "type": "arc",
            "center": {"x": 0.0, "y": 0.0},
            "radius": 100.0,
            "start_angle_deg": 0.0,
            "sweep_angle_deg": 90.0,
        }
    )
    assert isinstance(arc, geometry.Arc)
    assert math.isclose(arc.length_mm(), 50.0 * math.pi, rel_tol=1e-5)


def test_cubic_bezier_and_composite_geometry() -> None:
    """``CubicBezier`` and ``CompositeGeometry`` sample endpoints and lengths."""
    bezier = geometry.CubicBezier(
        p0=geometry.Point2D(0.0, 0.0),
        p1=geometry.Point2D(50.0, 0.0),
        p2=geometry.Point2D(50.0, 50.0),
        p3=geometry.Point2D(100.0, 50.0),
    )
    start = bezier.point_at(0.0)
    end = bezier.point_at(1.0)
    assert math.isclose(start.x, 0.0, abs_tol=1e-6)
    assert math.isclose(start.y, 0.0, abs_tol=1e-6)
    assert math.isclose(end.x, 100.0, abs_tol=1e-6)
    assert math.isclose(end.y, 50.0, abs_tol=1e-6)

    composite = geometry.CompositeGeometry(
        segments=(
            geometry.Line(geometry.Point2D(-100.0, 0.0), geometry.Point2D(0.0, 0.0)),
            bezier,
        )
    )
    assert composite.length_mm() > 100.0


def test_geometry_from_dict_rejects_unknown_type() -> None:
    """``geometry_from_dict`` raises ValueError for unsupported primitive types."""
    with pytest.raises(ValueError):
        geometry.geometry_from_dict({"type": "unknown_shape"})
