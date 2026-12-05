"""Dual-strategy discrete track solver package for ModuSlot Sketcher."""

from modules.sketcher.config import SketcherSolverConfig
from modules.sketcher.solver.base import (
    DEFAULT_MAX_ANGLE_DEG,
    DEFAULT_MAX_GAP_MM,
    STRATEGY_CONTINUOUS,
    STRATEGY_SECTIONAL,
    BaseSolver,
    BomItem,
    CatalogPartSpec,
    FittedPiece,
    SolverResult,
    SolverWorker,
    compute_angular_quantum,
    extract_2lane_catalog_parts,
)
from modules.sketcher.solver.continuous import ContinuousChainSolver
from modules.sketcher.solver.preprocessor import (
    SketcherPreprocessor,
    SystemMetrics,
    extract_system_metrics,
)
from modules.sketcher.solver.sectional import SectionalSolver


def create_solver(
    strategy: str = STRATEGY_SECTIONAL,
    max_gap_mm: float = DEFAULT_MAX_GAP_MM,
    max_angle_deg: float = DEFAULT_MAX_ANGLE_DEG,
    solver_config: SketcherSolverConfig | None = None,
) -> BaseSolver:
    """Instantiate a concrete ``BaseSolver`` matching ``strategy``."""
    norm = (strategy or STRATEGY_SECTIONAL).strip().lower()
    if norm == STRATEGY_CONTINUOUS:
        return ContinuousChainSolver(
            max_gap_mm=max_gap_mm,
            max_angle_deg=max_angle_deg,
            solver_config=solver_config,
        )
    return SectionalSolver(
        max_gap_mm=max_gap_mm,
        max_angle_deg=max_angle_deg,
        solver_config=solver_config,
    )


__all__ = [
    "BaseSolver",
    "BomItem",
    "CatalogPartSpec",
    "ContinuousChainSolver",
    "DEFAULT_MAX_ANGLE_DEG",
    "DEFAULT_MAX_GAP_MM",
    "FittedPiece",
    "STRATEGY_CONTINUOUS",
    "STRATEGY_SECTIONAL",
    "SectionalSolver",
    "SketcherPreprocessor",
    "SketcherSolverConfig",
    "SolverResult",
    "SolverWorker",
    "SystemMetrics",
    "compute_angular_quantum",
    "create_solver",
    "extract_2lane_catalog_parts",
    "extract_system_metrics",
]
