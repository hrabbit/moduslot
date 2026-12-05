"""Configuration schema and typed solver thresholds for the Sketcher module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from moduslot.core.config import ConfigManager, get_config_manager

STRATEGY_SECTIONAL_DEFAULT = "sectional"

DEFAULT_SKETCHER_CONFIG: dict[str, Any] = {
    # Legacy / existing Canvas & Drawing settings
    "grid_default_visible": True,
    "grid_spacing_mm": 100,
    "loop_snap_distance_mm": 30,
    "smoothing_strength": 2.0,
    "default_strategy": STRATEGY_SECTIONAL_DEFAULT,
    "max_allowed_gap_mm": 10.0,
    # Solver Pre-Processing (De-Jitter)
    "preprocess_resample_factor": 0.25,
    "preprocess_rdp_scale_factor": 0.20,
    "preprocess_sagitta_clamp_factor": 0.35,
    "preprocess_collinear_merge_deg": 12.0,
    # Tight-Feature Protection (Hairpins & Chicanes)
    "preprocess_corner_low_deg": 12.0,
    "preprocess_corner_high_deg": 20.0,
    "preprocess_corner_tol_mult": 0.25,
    "preprocess_chicane_inflection_deg": 12.0,
    # Solver Guardrails & Closure
    "solver_max_length_deviation_pct": 35,
    "solver_enforce_space_boundary": True,
    "solver_max_gap_mm": 15.0,
    "solver_max_angle_gap_deg": 5.0,
    # Named Configuration Profiles
    "active_profile": "Default",
}


def _clamp_float(val: Any, default: float, low: float, high: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def _clamp_int(val: Any, default: int, low: int, high: int) -> int:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


@dataclass(frozen=True)
class SketcherSolverConfig:
    """Typed, range-clamped solver pre-processing and guardrail thresholds."""

    preprocess_resample_factor: float = 0.25
    preprocess_rdp_scale_factor: float = 0.20
    preprocess_sagitta_clamp_factor: float = 0.35
    preprocess_collinear_merge_deg: float = 12.0

    preprocess_corner_low_deg: float = 12.0
    preprocess_corner_high_deg: float = 20.0
    preprocess_corner_tol_mult: float = 0.25
    preprocess_chicane_inflection_deg: float = 12.0

    solver_max_length_deviation_pct: int = 35
    solver_enforce_space_boundary: bool = True
    solver_max_gap_mm: float = 15.0
    solver_max_angle_gap_deg: float = 5.0

    @classmethod
    def from_mapping(cls, section: dict[str, Any] | None) -> SketcherSolverConfig:
        """Build a ``SketcherSolverConfig`` from a raw ``ConfigManager`` section dict."""
        data = section if isinstance(section, dict) else {}
        low_deg = _clamp_float(
            data.get("preprocess_corner_low_deg"),
            DEFAULT_SKETCHER_CONFIG["preprocess_corner_low_deg"],
            5.0,
            25.0,
        )
        high_deg = _clamp_float(
            data.get("preprocess_corner_high_deg"),
            DEFAULT_SKETCHER_CONFIG["preprocess_corner_high_deg"],
            10.0,
            45.0,
        )
        if high_deg < low_deg:
            high_deg = low_deg

        raw_enforce = data.get(
            "solver_enforce_space_boundary",
            DEFAULT_SKETCHER_CONFIG["solver_enforce_space_boundary"],
        )
        return cls(
            preprocess_resample_factor=_clamp_float(
                data.get("preprocess_resample_factor"),
                DEFAULT_SKETCHER_CONFIG["preprocess_resample_factor"],
                0.05,
                1.00,
            ),
            preprocess_rdp_scale_factor=_clamp_float(
                data.get("preprocess_rdp_scale_factor"),
                DEFAULT_SKETCHER_CONFIG["preprocess_rdp_scale_factor"],
                0.05,
                0.60,
            ),
            preprocess_sagitta_clamp_factor=_clamp_float(
                data.get("preprocess_sagitta_clamp_factor"),
                DEFAULT_SKETCHER_CONFIG["preprocess_sagitta_clamp_factor"],
                0.10,
                1.00,
            ),
            preprocess_collinear_merge_deg=_clamp_float(
                data.get("preprocess_collinear_merge_deg"),
                DEFAULT_SKETCHER_CONFIG["preprocess_collinear_merge_deg"],
                2.0,
                25.0,
            ),
            preprocess_corner_low_deg=low_deg,
            preprocess_corner_high_deg=high_deg,
            preprocess_corner_tol_mult=_clamp_float(
                data.get("preprocess_corner_tol_mult"),
                DEFAULT_SKETCHER_CONFIG["preprocess_corner_tol_mult"],
                0.05,
                0.80,
            ),
            preprocess_chicane_inflection_deg=_clamp_float(
                data.get("preprocess_chicane_inflection_deg"),
                DEFAULT_SKETCHER_CONFIG["preprocess_chicane_inflection_deg"],
                5.0,
                30.0,
            ),
            solver_max_length_deviation_pct=_clamp_int(
                data.get("solver_max_length_deviation_pct"),
                DEFAULT_SKETCHER_CONFIG["solver_max_length_deviation_pct"],
                10,
                100,
            ),
            solver_enforce_space_boundary=bool(raw_enforce),
            solver_max_gap_mm=_clamp_float(
                data.get("solver_max_gap_mm"),
                DEFAULT_SKETCHER_CONFIG["solver_max_gap_mm"],
                1.0,
                50.0,
            ),
            solver_max_angle_gap_deg=_clamp_float(
                data.get("solver_max_angle_gap_deg"),
                DEFAULT_SKETCHER_CONFIG["solver_max_angle_gap_deg"],
                0.5,
                15.0,
            ),
        )

    @classmethod
    def from_config_manager(
        cls,
        config_manager: ConfigManager | None = None,
    ) -> SketcherSolverConfig:
        """Read fresh ``sketcher`` threshold values from ``ConfigManager``."""
        cfg = config_manager if config_manager is not None else get_config_manager()
        return cls.from_mapping(cfg.get_section("sketcher"))
