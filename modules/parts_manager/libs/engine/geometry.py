"""Generic parametric geometry evaluators for Layer 3 guide slot mathematics.

Provides ``LineGeometry``, ``ArcGeometry``, ``CubicBezierGeometry``, and
``CompositeGeometry`` backed by pure-Python mathematical primitives.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PRIMITIVES_PATH = Path(__file__).resolve().parent / "core" / "primitives.py"
_MOD_NAME = "modules.parts_manager.libs.engine._core_primitives"


def _load_primitives():
    existing = sys.modules.get(_MOD_NAME)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(_MOD_NAME, _PRIMITIVES_PATH)
    if spec is None or spec.loader is None:
        msg = f"Unable to load core primitives from {_PRIMITIVES_PATH}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MOD_NAME] = module
    spec.loader.exec_module(module)
    return module


_primitives = _load_primitives()

Point2D = _primitives.Point2D
Vector2D = _primitives.Vector2D
IGeometryEvaluator = _primitives.IGeometryEvaluator
LineGeometry = _primitives.Line
ArcGeometry = _primitives.Arc
CubicBezierGeometry = _primitives.CubicBezier
CompositeGeometry = _primitives.CompositeGeometry
geometry_from_dict = _primitives.geometry_from_dict

__all__ = [
    "ArcGeometry",
    "CompositeGeometry",
    "CubicBezierGeometry",
    "IGeometryEvaluator",
    "LineGeometry",
    "Point2D",
    "Vector2D",
    "geometry_from_dict",
]
