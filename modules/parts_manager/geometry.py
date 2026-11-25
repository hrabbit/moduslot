"""Bridge loader for pure-Python geometry primitives in ``modules/parts_manager/libs/engine``."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_PRIMITIVES_PATH = Path(__file__).resolve().parent / "libs" / "engine" / "core" / "primitives.py"
_MODULE_NAME = "modules.parts_manager._libs_primitives"


def _load_primitives_module():
    existing = sys.modules.get(_MODULE_NAME)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(_MODULE_NAME, _PRIMITIVES_PATH)
    if spec is None or spec.loader is None:
        msg = f"Unable to load geometry primitives from {_PRIMITIVES_PATH}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE_NAME] = module
    spec.loader.exec_module(module)
    return module


_primitives = _load_primitives_module()

Point2D = _primitives.Point2D
Vector2D = _primitives.Vector2D
Line = _primitives.Line
Arc = _primitives.Arc
CubicBezier = _primitives.CubicBezier
CompositeGeometry = _primitives.CompositeGeometry
geometry_from_dict = _primitives.geometry_from_dict

__all__ = [
    "Arc",
    "CompositeGeometry",
    "CubicBezier",
    "Line",
    "Point2D",
    "Vector2D",
    "geometry_from_dict",
]
