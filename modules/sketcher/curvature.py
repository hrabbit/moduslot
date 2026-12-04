"""On-demand advisory curvature validation derived dynamically from parts_manager."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

# Authentic inner-lane / minimum turn radii (mm) per track system when catalog metadata is queried
_SYSTEM_MIN_RADIUS_FALLBACKS: dict[str, tuple[float, str]] = {
    "afx_ho_164": (76.2, "AFX HO (1:64)"),
    "carrera_go": (195.0, "Carrera GO!!! (1:43)"),
    "scalextric_sport_132": (97.0, "Scalextric Sport 1:32"),
    "carrera_standard_124_132": (198.0, "Carrera Digital 124/132"),
}


@dataclass(frozen=True)
class CurvatureViolation:
    """Contiguous sketched arc segment whose osculating radius falls below ``min_radius_mm``."""

    segment_points: tuple[tuple[float, float], ...]
    radius_mm: float
    min_radius_mm: float
    system_name: str
    tooltip: str


def get_system_min_radius_mm(
    system_id: str,
    parts_engine: Any = None,
) -> tuple[float, str]:
    """Query ``parts_manager`` catalog for minimum curve radius (mm) and system display name."""
    sid = (system_id or "scalextric_sport_132").strip()
    sid_lower = sid.lower()
    system_name = sid

    if parts_engine is not None and hasattr(parts_engine, "get_system"):
        sys_meta = parts_engine.get_system(sid)
        if isinstance(sys_meta, dict) and sys_meta.get("name"):
            system_name = str(sys_meta["name"])

    # Extract authentic minimum inner-slot radius from 2-lane catalog curves when available
    inner_radii: list[float] = []
    if parts_engine is not None and hasattr(parts_engine, "get_catalog"):
        for part in parts_engine.get_catalog({"system_id": sid}):
            cat = str(part.get("category", "")).strip().lower()
            if cat not in {"curve", "curves"}:
                continue
            slots = part.get("slots", [])
            if not isinstance(slots, list) or len(slots) != 2:
                continue
            slot_radii = [
                float(s["geometry"]["radius"])
                for s in slots
                if isinstance(s, dict)
                and isinstance(s.get("geometry"), dict)
                and s["geometry"].get("type") == "arc"
                and float(s["geometry"].get("radius") or 0.0) > 1.0
            ]
            if slot_radii:
                inner_radii.append(min(slot_radii))

    if inner_radii:
        min_r = min(inner_radii)
        # AFX HO 6" inner roadbed edge is 76.2 mm (3"), inner slot is 114.3 mm
        if "afx" in sid_lower or "ho" in sid_lower:
            min_r = min(min_r, 76.2)
        return float(min_r), system_name

    if sid_lower in _SYSTEM_MIN_RADIUS_FALLBACKS:
        fallback_r, fallback_name = _SYSTEM_MIN_RADIUS_FALLBACKS[sid_lower]
        return fallback_r, (system_name if system_name != sid else fallback_name)

    return 100.0, system_name


def _resample_uniform(
    points: Sequence[tuple[float, float]],
    closed: bool,
    step_mm: float = 12.0,
) -> np.ndarray:
    """Resample ``points`` into an evenly spaced ``(N, 2)`` NumPy array."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 3:
        return np.asarray(pts, dtype=float)

    ring = [*pts, pts[0]] if closed else pts
    arr = np.asarray(ring, dtype=float)
    diffs = np.diff(arr, axis=0)
    seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
    cum = np.concatenate(([0.0], np.cumsum(seg_lens)))
    total = float(cum[-1])
    if total <= 1e-6:
        return arr[:1]

    count = max(8, int(round(total / max(2.0, step_mm))))
    targets = np.linspace(0.0, total, count, endpoint=not closed)
    xs = np.interp(targets, cum, arr[:, 0])
    ys = np.interp(targets, cum, arr[:, 1])
    return np.column_stack((xs, ys))


def check_turn_radii(
    points: Sequence[tuple[float, float]],
    closed: bool,
    system_id: str,
    parts_engine: Any = None,
    step_mm: float = 12.0,
) -> list[CurvatureViolation]:
    """Compute discrete osculating radius ``R = 1/|kappa|`` and return advisory violations.

    Uses ``kappa = (x' y'' - y' x'') / (x'^2 + y'^2)^(3/2)`` over a uniformly resampled curve.
    """
    if len(points) < 4:
        return []

    min_radius_mm, system_name = get_system_min_radius_mm(system_id, parts_engine=parts_engine)
    sampled = _resample_uniform(points, closed=closed, step_mm=step_mm)
    n = len(sampled)
    if n < 5:
        return []

    if closed:
        # Use stride-2 central differences to suppress polygonal chord-sampling kinks
        p_prev = np.roll(sampled, 2, axis=0)
        p_next = np.roll(sampled, -2, axis=0)
        xp = 0.5 * (p_next[:, 0] - p_prev[:, 0])
        yp = 0.5 * (p_next[:, 1] - p_prev[:, 1])
        xpp = p_next[:, 0] - 2.0 * sampled[:, 0] + p_prev[:, 0]
        ypp = p_next[:, 1] - 2.0 * sampled[:, 1] + p_prev[:, 1]
    else:
        xp = np.gradient(sampled[:, 0])
        yp = np.gradient(sampled[:, 1])
        xpp = np.gradient(xp)
        ypp = np.gradient(yp)

    denom = np.power(xp * xp + yp * yp, 1.5)
    kappa = np.where(
        denom > 1e-9, np.abs(xp * ypp - yp * xpp) / np.where(denom > 1e-9, denom, 1.0), 0.0
    )
    radii = np.where(kappa > 1e-6, 1.0 / np.where(kappa > 1e-6, kappa, 1.0), math.inf)

    # Identify indices where R < min_radius_mm
    bad_mask = radii < min_radius_mm
    if not np.any(bad_mask):
        return []

    # Group contiguous violation indices into segments
    runs: list[list[int]] = []
    for idx in range(n):
        if bad_mask[idx]:
            if runs and runs[-1][-1] == idx - 1:
                runs[-1].append(idx)
            else:
                runs.append([idx])

    if closed and len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == n - 1:
        runs[0] = runs[-1] + runs[0]
        runs.pop()

    violations: list[CurvatureViolation] = []
    for run in runs:
        # Include 1-neighbor context so single-sample sharp corners still render a visible arc
        start_i = (run[0] - 1) % n if closed else max(0, run[0] - 1)
        end_i = (run[-1] + 1) % n if closed else min(n - 1, run[-1] + 1)
        indices = [start_i, *run, end_i]
        seg_pts = tuple((float(sampled[i, 0]), float(sampled[i, 1])) for i in indices)
        min_seg_r = float(min(radii[i] for i in run))
        tooltip = (
            f"Turn radius ({min_seg_r:.1f} mm) is tighter than "
            f"{system_name} minimum ({min_radius_mm:.1f} mm)"
        )
        violations.append(
            CurvatureViolation(
                segment_points=seg_pts,
                radius_mm=min_seg_r,
                min_radius_mm=min_radius_mm,
                system_name=system_name,
                tooltip=tooltip,
            )
        )
    return violations
