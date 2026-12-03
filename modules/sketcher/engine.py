"""Decoupled background engine for Track Sketcher vision extraction and discrete track solving."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

from modules.sketcher.solver import DiscreteTrackSolver, SolverResult
from modules.sketcher.vision import ExtractionResult, TrackImageExtractor
from modules.track_designer.space_selector import load_space_underlay
from moduslot.core import paths
from moduslot.modules.base import BaseEngine

DEFAULT_BRAND_ID = "scalextric"
DEFAULT_SYSTEM_ID = "scalextric_sport_132"
DEFAULT_BOUNDARY_PRESETS: tuple[tuple[str, float, float], ...] = (
    ("3000 x 1500 mm", 3000.0, 1500.0),
    ("4000 x 2000 mm", 4000.0, 2000.0),
    ("2400 x 1200 mm", 2400.0, 1200.0),
)


class SolverWorker(QThread):
    """Dedicated background worker thread executing ``DiscreteTrackSolver`` asynchronously."""

    progress_changed = Signal(int, str)
    solution_ready = Signal(object, object, bool)
    failed = Signal(str)

    def __init__(
        self,
        solver: DiscreteTrackSolver,
        spline_points: Sequence[tuple[float, float]],
        system_id: str,
        closed: bool = True,
        parts_engine: Any = None,
        tolerance: float | None = None,
        space_underlay_path: str | None = None,
        reference_image_path: str | None = None,
        space_bounds: tuple[float, float, float, float] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._solver = solver
        self._spline_points = [(float(p[0]), float(p[1])) for p in spline_points]
        self._system_id = system_id
        self._closed = bool(closed)
        self._parts_engine = parts_engine
        self._tolerance = tolerance
        self._space_underlay_path = space_underlay_path
        self._reference_image_path = reference_image_path
        self._space_bounds = space_bounds

    def run(self) -> None:
        """Execute discrete track fitting and emit progress + final solution signals."""
        try:
            result = self._solver.snap(
                spline_points=self._spline_points,
                system_id=self._system_id,
                closed=self._closed,
                parts_engine=self._parts_engine,
                tolerance=self._tolerance,
                progress_callback=lambda pct, msg: self.progress_changed.emit(pct, msg),
                space_bounds=self._space_bounds,
            )
            track_set = (
                result.to_track_set_dict(
                    name="Sketched Track Layout",
                    space_underlay_path=self._space_underlay_path,
                    reference_image_path=self._reference_image_path,
                )
                if result.success and result.is_closed and result.pieces
                else None
            )
            result.track_set = track_set
            self.solution_ready.emit(track_set, result, result.is_closed)
        except Exception as exc:
            self.failed.emit(str(exc))


class SketcherEngine(BaseEngine):
    """Background computational engine for the Track Sketcher module.

    Executes cleanly inside an isolated worker ``QThread`` without touching PySide6 widgets.
    """

    solution_ready = Signal(object)
    image_extracted = Signal(object)
    dirty_changed = Signal(bool)
    progress_updated = Signal(int, str)

    def __init__(
        self,
        parts_engine: Any = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._parts_engine: Any = parts_engine
        self._extractor = TrackImageExtractor()
        self._solver = DiscreteTrackSolver()
        self._brand_id: str = DEFAULT_BRAND_ID
        self._system_id: str = DEFAULT_SYSTEM_ID
        self._last_result: SolverResult | None = None
        self._last_extraction: ExtractionResult | None = None
        self._reference_image_path: str | None = None
        self._space_underlay_path: str | None = None
        self._dirty: bool = False

    @property
    def solver(self) -> DiscreteTrackSolver:
        """Return the underlying ``DiscreteTrackSolver`` instance."""
        return self._solver

    @property
    def tolerance(self) -> float:
        """Return the active tracing tolerance (0.00..1.00)."""
        return self._solver.tolerance

    def set_tolerance(self, value: float) -> float:
        """Update tracing tolerance without triggering a track solve."""
        self._solver.tolerance = value
        return self._solver.tolerance

    @property
    def parts_engine(self) -> Any:
        """Return the bound ``PartsManagerEngine`` instance, if available."""
        return self._parts_engine

    def set_parts_engine(self, parts_engine: Any) -> None:
        """Bind the upstream ``PartsManagerEngine`` for catalog queries."""
        self._parts_engine = parts_engine

    @property
    def brand_id(self) -> str:
        """Return the active track brand identifier."""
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
    def last_result(self) -> SolverResult | None:
        """Return the most recent ``SolverResult``, or ``None``."""
        return self._last_result

    @property
    def last_extraction(self) -> ExtractionResult | None:
        """Return the most recent ``ExtractionResult``, or ``None``."""
        return self._last_extraction

    @property
    def reference_image_path(self) -> str | None:
        """Return the path to the active reference backdrop image, if any."""
        return self._reference_image_path

    @reference_image_path.setter
    def reference_image_path(self, value: str | None) -> None:
        self._reference_image_path = value

    @property
    def space_underlay_path(self) -> str | None:
        """Return the path to the active Space boundary underlay file, if any."""
        return self._space_underlay_path

    @space_underlay_path.setter
    def space_underlay_path(self, value: str | None) -> None:
        self._space_underlay_path = value

    @property
    def is_dirty(self) -> bool:
        """Return True if the sketch has unsaved modifications."""
        return self._dirty

    def set_dirty(self, dirty: bool) -> None:
        """Update dirty state and emit ``dirty_changed`` on transition."""
        flag = bool(dirty)
        if flag != self._dirty:
            self._dirty = flag
            self.dirty_changed.emit(flag)

    def get_brands(self) -> list[dict[str, Any]]:
        """Query registered brands from ``parts_manager``, with safe defaults."""
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_brands"):
            brands = self._parts_engine.get_brands()
            if brands:
                return list(brands)
        return [
            {"brand_id": "scalextric", "name": "Scalextric (1:32)"},
            {"brand_id": "carrera", "name": "Carrera (1:24 / 1:32)"},
            {"brand_id": "afx", "name": "Tomy AFX (HO 1:64)"},
            {"brand_id": "ninco", "name": "Ninco (1:32)"},
            {"brand_id": "policar", "name": "Policar (1:32)"},
        ]

    def get_systems(self, brand_id: str | None = None) -> list[dict[str, Any]]:
        """Query registered track systems for ``brand_id`` from ``parts_manager``."""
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
                "name": "Tomy AFX Track (HO 1:64)",
            },
        ]
        if brand_id:
            target = brand_id.strip().lower()
            filtered = [s for s in defaults if s["brand_id"] == target]
            return filtered if filtered else defaults
        return defaults

    @staticmethod
    def list_boundary_presets() -> list[tuple[str, float, float]]:
        """Return standard rectangular table boundary presets ``(label, width_mm, height_mm)``."""
        return list(DEFAULT_BOUNDARY_PRESETS)

    @staticmethod
    def list_saved_spaces() -> list[Path]:
        """Return sorted saved Space files from ``~/.moduslot/documents/spaces/``."""
        spaces_dir = paths.get_documents_dir() / "spaces"
        if not spaces_dir.is_dir():
            return []
        supported_suffixes = {".msspace", ".json"}
        return sorted(
            p
            for p in spaces_dir.iterdir()
            if p.is_file() and p.suffix.lower() in supported_suffixes
        )

    @staticmethod
    def describe_space_file(path: Path) -> str:
        """Format a saved Space file as ``'Space Name (W x H mm)'``."""
        data = load_space_underlay(path)
        if data is None or not data.is_valid:
            return path.stem
        xs = [pt[0] for poly in data.outer_polygons for pt in poly]
        ys = [pt[1] for poly in data.outer_polygons for pt in poly]
        if not xs or not ys:
            return data.name or path.stem
        w_mm = round(max(xs) - min(xs))
        h_mm = round(max(ys) - min(ys))
        label = data.name.strip() if data.name and data.name.strip() else path.stem
        return f"{label} ({w_mm} x {h_mm} mm)"

    def extract_image(
        self,
        image_path: Path | str,
        scale_mm_per_px: float = 2.0,
        min_spur_px: int = 15,
    ) -> ExtractionResult:
        """Run the OpenCV/NumPy centerline extraction pipeline on ``image_path``."""
        result = self._extractor.extract_from_file(
            image_path,
            scale_mm_per_px=scale_mm_per_px,
            min_spur_px=min_spur_px,
        )
        self._reference_image_path = str(Path(image_path).resolve())
        self._last_extraction = result
        self.set_dirty(True)
        self.image_extracted.emit(result)
        return result

    def solve_spline(
        self,
        spline_points: Sequence[tuple[float, float]],
        closed: bool = True,
        system_id: str | None = None,
        tolerance: float | None = None,
        progress_callback: Callable[[int, str], None] | None = None,
        space_bounds: tuple[float, float, float, float] | None = None,
    ) -> SolverResult:
        """Solve discrete catalog track pieces for ``spline_points`` and emit ``solution_ready``."""
        target_sys = system_id if system_id else self._system_id

        def _forward_progress(pct: int, msg: str) -> None:
            self.progress_updated.emit(pct, msg)
            if progress_callback is not None:
                progress_callback(pct, msg)

        result = self._solver.snap(
            spline_points=spline_points,
            system_id=target_sys,
            closed=closed,
            parts_engine=self._parts_engine,
            tolerance=tolerance,
            progress_callback=_forward_progress,
            space_bounds=space_bounds,
        )
        self._last_result = result
        self.solution_ready.emit(result)
        return result

    def set_last_result(self, result: SolverResult | None) -> None:
        """Record a ``SolverResult`` produced by an asynchronous ``SolverWorker``."""
        self._last_result = result
        if result is not None:
            self.solution_ready.emit(result)

    def clear_last_result(self) -> None:
        """Reset cached ``SolverResult`` when the sketch is cleared."""
        self._last_result = None

    def export_track_set_json(
        self,
        output_path: Path | None = None,
        name: str = "Sketched Track Layout",
        include_reference_image: bool = True,
    ) -> Path | None:
        """Serialize the last solved layout to ``~/.moduslot/documents/tracks/{name}.json``."""
        payload = self.build_track_set_payload(
            name=name,
            include_reference_image=include_reference_image,
        )
        if payload is None:
            return None
        safe_stem = "".join(
            ch if (ch.isalnum() or ch in {"-", "_"}) else "_" for ch in name.strip().lower()
        ).strip("_")
        if not safe_stem:
            safe_stem = "sketched_track"
        target = (
            output_path if output_path is not None else paths.get_tracks_dir() / f"{safe_stem}.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return target

    def build_track_set_payload(
        self,
        name: str = "Sketched Track Layout",
        include_reference_image: bool = True,
    ) -> dict[str, Any] | None:
        """Build a Tier 5 ``TrackSet`` / ``TrackCircuitGraph`` JSON payload from a closed solve."""
        if (
            self._last_result is None
            or not self._last_result.pieces
            or not self._last_result.is_closed
        ):
            return None
        ref_path = self._reference_image_path if include_reference_image else None
        return self._last_result.to_track_set_dict(
            name=name,
            space_underlay_path=self._space_underlay_path,
            reference_image_path=ref_path,
        )
