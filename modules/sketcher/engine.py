"""Decoupled background engine for the Sketcher module (zero PySide6 widget dependencies)."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.sketcher.config import SketcherSolverConfig
from modules.sketcher.curvature import CurvatureViolation, check_turn_radii
from modules.sketcher.solver import (
    DEFAULT_MAX_GAP_MM,
    STRATEGY_SECTIONAL,
    BaseSolver,
    SolverResult,
    create_solver,
)
from modules.sketcher.solver.base import FittedPiece, resolve_generated_track_mode
from modules.sketcher.storage import (
    RecentSketchesManager,
    SketchDocument,
    load_sketch_document,
    save_sketch_document,
)
from modules.spaces.models import SpaceDocument
from moduslot.core import paths
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.modules.base import BaseEngine


def load_space_polygons(
    space_path: Path,
) -> tuple[str, list[list[tuple[float, float]]], list[list[tuple[float, float]]]] | None:
    """Parse a Space JSON/``.msspace`` file into ``(name, outer_polygons, hole_polygons)``."""
    if not space_path.is_file():
        return None
    try:
        raw = json.loads(space_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None

    name = str(raw.get("name") or space_path.stem)

    # Format 1: Native SpaceDocument (handles + segments)
    if "handles" in raw and "segments" in raw:
        try:
            doc = SpaceDocument.from_dict(raw)
            outer_polys: list[list[tuple[float, float]]] = []
            hole_polys: list[list[tuple[float, float]]] = []
            for loop in doc.rebuild_loops():
                pts = [(p.x, p.y) for p in loop.to_polyline()]
                if len(pts) >= 3:
                    if getattr(loop, "is_hole", False):
                        hole_polys.append(pts)
                    else:
                        outer_polys.append(pts)
            if outer_polys:
                return name, outer_polys, hole_polys
        except Exception:
            pass

    # Format 2: Direct outer_polygons / boundary_polygon JSON
    raw_outers = raw.get("outer_polygons")
    if isinstance(raw_outers, list) and raw_outers:
        outers = [
            [
                (float(p[0]), float(p[1]))
                for p in poly
                if isinstance(p, (list, tuple)) and len(p) >= 2
            ]
            for poly in raw_outers
            if isinstance(poly, list)
        ]
        outers = [p for p in outers if len(p) >= 3]
        if outers:
            return name, outers, []

    raw_poly = raw.get("boundary_polygon")
    if isinstance(raw_poly, list) and len(raw_poly) >= 3:
        pts_list: list[tuple[float, float]] = []
        for pt in raw_poly:
            if isinstance(pt, dict) and "x" in pt and "y" in pt:
                pts_list.append((float(pt["x"]), float(pt["y"])))
            elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
                pts_list.append((float(pt[0]), float(pt[1])))
        if len(pts_list) >= 3:
            return name, [pts_list], []

    return None


class SketcherEngine(BaseEngine):
    """Background computational engine for catalog lookup, curvature checks, and track solving."""

    solution_ready = Signal(object)
    dirty_changed = Signal(bool)

    def __init__(
        self,
        parts_engine: Any = None,
        config_manager: ConfigManager | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._parts_engine = parts_engine
        self._config_manager = config_manager
        self._recent_manager = RecentSketchesManager(config_manager=config_manager)

        self._brand_id: str = "scalextric"
        self._system_id: str = "scalextric_sport_132"
        self._space_id: str = ""
        self._space_path: Path | None = None
        self._strategy: str = STRATEGY_SECTIONAL
        self._max_allowed_gap_mm: float = DEFAULT_MAX_GAP_MM
        self._last_result: SolverResult | None = None
        self._current_file_path: Path | None = None
        self._dirty: bool = False

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    @property
    def parts_engine(self) -> Any:
        """Return the bound ``PartsManagerEngine`` instance, if available."""
        return self._parts_engine

    def set_parts_engine(self, parts_engine: Any) -> None:
        """Bind the upstream ``PartsManagerEngine``."""
        self._parts_engine = parts_engine

    @property
    def brand_id(self) -> str:
        """Return the active brand identifier."""
        return self._brand_id

    @property
    def system_id(self) -> str:
        """Return the active track system identifier."""
        return self._system_id

    def set_track_system(self, brand_id: str, system_id: str) -> None:
        """Update the active brand and track system identifiers."""
        if brand_id.strip():
            self._brand_id = brand_id.strip()
        if system_id.strip():
            self._system_id = system_id.strip()

    @property
    def space_id(self) -> str:
        """Return the active Space identifier."""
        return self._space_id

    @property
    def space_path(self) -> Path | None:
        """Return the active Space file path, if any."""
        return self._space_path

    def set_active_space(self, space_path: Path | None, space_id: str = "") -> None:
        """Record the active Space diagram path and identifier."""
        self._space_path = space_path
        self._space_id = space_id or (space_path.stem if space_path is not None else "")

    @property
    def strategy(self) -> str:
        """Return the active solver strategy key."""
        return self._strategy

    def set_strategy(self, strategy: str) -> None:
        """Select solver strategy (``sectional`` or ``continuous``)."""
        if strategy.strip():
            self._strategy = strategy.strip().lower()

    @property
    def max_allowed_gap_mm(self) -> float:
        """Return the maximum closure gap tolerance (mm)."""
        return self._max_allowed_gap_mm

    def set_max_allowed_gap_mm(self, gap_mm: float) -> None:
        """Update the maximum closure gap tolerance (mm)."""
        self._max_allowed_gap_mm = max(1.0, float(gap_mm))

    @property
    def last_result(self) -> SolverResult | None:
        """Return the most recent ``SolverResult``, or ``None``."""
        return self._last_result

    def set_last_result(self, result: SolverResult | None) -> None:
        """Record a ``SolverResult`` from an async worker and emit ``solution_ready``."""
        self._last_result = result
        if result is not None:
            self.solution_ready.emit(result)

    def clear_last_result(self) -> None:
        """Clear cached solver result."""
        self._last_result = None

    @property
    def current_file_path(self) -> Path | None:
        """Return the active ``.mssketch`` document path, if saved."""
        return self._current_file_path

    @current_file_path.setter
    def current_file_path(self, path: Path | None) -> None:
        self._current_file_path = path

    @property
    def is_dirty(self) -> bool:
        """Return True when the active sketch has unsaved edits."""
        return self._dirty

    def set_dirty(self, dirty: bool) -> None:
        """Update dirty state and emit ``dirty_changed`` on transitions."""
        flag = bool(dirty)
        if flag != self._dirty:
            self._dirty = flag
            self.dirty_changed.emit(flag)

    @property
    def recent_manager(self) -> RecentSketchesManager:
        """Return the MRU recent sketches manager."""
        return self._recent_manager

    def get_brands(self) -> list[dict[str, Any]]:
        """Query registered brands from ``parts_manager``, with safe defaults."""
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_brands"):
            brands = self._parts_engine.get_brands()
            if brands:
                return list(brands)
        return [
            {"brand_id": "scalextric", "name": "Scalextric"},
            {"brand_id": "carrera", "name": "Carrera"},
            {"brand_id": "afx", "name": "Tomy AFX"},
        ]

    def get_systems(self, brand_id: str | None = None) -> list[dict[str, Any]]:
        """Query registered track systems from ``parts_manager``, optionally filtered."""
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_systems"):
            systems = self._parts_engine.get_systems(brand_id=brand_id)
            if systems:
                return list(systems)
        defaults = [
            {
                "system_id": "scalextric_sport_132",
                "brand_id": "scalextric",
                "name": "Scalextric Sport 1:32 Track",
            },
            {
                "system_id": "carrera_standard_124_132",
                "brand_id": "carrera",
                "name": "Carrera Digital 124/132 Standard Track",
            },
            {
                "system_id": "carrera_go",
                "brand_id": "carrera",
                "name": "Carrera GO!!! (1:43)",
            },
            {
                "system_id": "afx_ho_164",
                "brand_id": "afx",
                "name": "AFX HO (1:64)",
            },
        ]
        if brand_id:
            target = brand_id.strip().lower()
            filtered = [s for s in defaults if s["brand_id"] == target]
            return filtered if filtered else defaults
        return defaults

    @staticmethod
    def list_saved_spaces() -> list[Path]:
        """Return sorted Space diagram files from ``~/.moduslot/documents/spaces/``."""
        spaces_dir = paths.get_documents_dir() / "spaces"
        if not spaces_dir.is_dir():
            return []
        return sorted(
            p
            for p in spaces_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".json", ".msspace"}
        )

    def check_curvature(
        self,
        points: Sequence[tuple[float, float]],
        closed: bool = True,
    ) -> list[CurvatureViolation]:
        """Run advisory turn-radius validation against the active track system."""
        return check_turn_radii(
            points,
            closed=closed,
            system_id=self._system_id,
            parts_engine=self._parts_engine,
        )

    def build_solver(self, strategy: str | None = None) -> BaseSolver:
        """Instantiate the requested solver with fresh ``ConfigManager`` thresholds."""
        solver_cfg = SketcherSolverConfig.from_config_manager(self._cfg())
        return create_solver(
            strategy=strategy or self._strategy,
            max_gap_mm=solver_cfg.solver_max_gap_mm,
            max_angle_deg=solver_cfg.solver_max_angle_gap_deg,
            solver_config=solver_cfg,
        )

    def resolve_track_mode(self, pieces: Sequence[FittedPiece] = ()) -> str:
        """Resolve default ``track_mode`` for the active system and generated pieces."""
        return resolve_generated_track_mode(
            self._system_id,
            pieces=pieces,
            parts_engine=self._parts_engine,
        )

    def solve_sync(
        self,
        stroke_points: Sequence[tuple[float, float]],
        strategy: str | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
    ) -> SolverResult:
        """Run the active solver synchronously and record the result."""
        solver = self.build_solver(strategy=strategy)
        result = solver.solve(
            stroke_points=stroke_points,
            system_id=self._system_id,
            parts_engine=self._parts_engine,
            progress_callback=progress_callback,
        )
        if result.success and result.is_closed:
            track_mode = self.resolve_track_mode(result.pieces)
            result.track_set = result.to_track_set_dict(
                space_underlay_path=str(self._space_path) if self._space_path else None,
                track_mode=track_mode,
                flow_direction="forward",
            )
        self.set_last_result(result)
        return result

    def save_document(
        self,
        target_path: Path,
        stroke_points: Sequence[tuple[float, float]],
        is_closed: bool,
    ) -> Path:
        """Persist current sketch state to ``target_path`` (``.mssketch``)."""
        doc = SketchDocument(
            space_id=self._space_id,
            space_path=str(self._space_path) if self._space_path else None,
            brand_id=self._brand_id,
            system_id=self._system_id,
            stroke_points=[(float(x), float(y)) for x, y in stroke_points],
            is_closed=bool(is_closed),
            generated_track=(
                self._last_result.track_set
                if self._last_result is not None and self._last_result.success
                else None
            ),
        )
        saved = save_sketch_document(doc, target_path)
        self._current_file_path = saved
        self._recent_manager.add_recent(saved)
        self.set_dirty(False)
        return saved

    def load_document(self, path: Path) -> SketchDocument | None:
        """Load a ``.mssketch`` document and update engine metadata."""
        doc = load_sketch_document(path)
        if doc is None:
            return None
        self._brand_id = doc.brand_id
        self._system_id = doc.system_id
        self._space_id = doc.space_id
        self._space_path = Path(doc.space_path) if doc.space_path else None
        self._current_file_path = path
        self._recent_manager.add_recent(path)
        self.set_dirty(False)
        return doc

    def export_handoff_payload(self) -> dict[str, Any] | None:
        """Serialize closed track + active Space into a Track Designer hand-off payload."""
        if (
            self._last_result is None
            or not self._last_result.success
            or not self._last_result.is_closed
            or not self._last_result.pieces
        ):
            return None

        space_str = str(self._space_path) if self._space_path is not None else None
        track_mode = self.resolve_track_mode(self._last_result.pieces)
        flow_direction = "forward"
        track_set = self._last_result.to_track_set_dict(
            name=self._space_id or "Sketched Track Layout",
            space_underlay_path=space_str,
            track_mode=track_mode,
            flow_direction=flow_direction,
        )
        # Write a seed file under ~/.moduslot/documents/tracks/ for Track Designer hand-off
        tracks_dir = paths.get_tracks_dir()
        tracks_dir.mkdir(parents=True, exist_ok=True)
        seed_path = tracks_dir / "sketcher_handoff.json"
        seed_path.write_text(json.dumps(track_set, indent=2) + "\n", encoding="utf-8")

        return {
            "source_module": "sketcher",
            "track_path": str(seed_path),
            "track_set": track_set,
            "metadata": dict(track_set["metadata"]),
            "track_mode": track_mode,
            "flow_direction": flow_direction,
            "pieces": track_set["pieces"],
            "bom": track_set["bom"],
            "space_id": self._space_id,
            "space_underlay_path": space_str,
            "brand_id": self._brand_id,
            "system_id": self._system_id,
        }
