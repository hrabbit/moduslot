"""Decoupled background engine for Track Sketcher vision extraction and discrete track solving."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from modules.sketcher.solver import DiscreteTrackSolver, SolverResult
from modules.sketcher.vision import ExtractionResult, TrackImageExtractor
from moduslot.core import paths
from moduslot.modules.base import BaseEngine

DEFAULT_BRAND_ID = "scalextric"
DEFAULT_SYSTEM_ID = "scalextric_sport_132"


class SketcherEngine(BaseEngine):
    """Background computational engine for the Track Sketcher module.

    Executes cleanly inside an isolated worker ``QThread`` without touching PySide6 widgets.
    """

    solution_ready = Signal(object)
    image_extracted = Signal(object)
    dirty_changed = Signal(bool)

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
            {"brand_id": "scalextric", "name": "Scalextric"},
            {"brand_id": "carrera", "name": "Carrera"},
            {"brand_id": "scx", "name": "SCX"},
            {"brand_id": "ninco", "name": "Ninco"},
            {"brand_id": "afx", "name": "AFX"},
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
                "name": "Carrera GO!!!",
            },
        ]
        if brand_id:
            target = brand_id.strip().lower()
            filtered = [s for s in defaults if s["brand_id"] == target]
            return filtered if filtered else defaults
        return defaults

    @staticmethod
    def list_saved_spaces() -> list[Path]:
        """Return sorted saved Space files from ``~/.moduslot/documents/spaces/``."""
        spaces_dir = paths.get_documents_dir() / "spaces"
        if not spaces_dir.is_dir():
            return []
        supported_suffixes = {".msspace", ".json", ".sfspace"}
        return sorted(
            p
            for p in spaces_dir.iterdir()
            if p.is_file() and p.suffix.lower() in supported_suffixes
        )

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
    ) -> SolverResult:
        """Solve discrete catalog track pieces for ``spline_points`` and emit ``solution_ready``."""
        target_sys = system_id if system_id else self._system_id
        result = self._solver.solve_layout(
            spline_points=spline_points,
            system_id=target_sys,
            closed=closed,
            parts_engine=self._parts_engine,
        )
        self._last_result = result
        self.solution_ready.emit(result)
        return result

    def build_track_set_payload(
        self,
        name: str = "Sketched Track Layout",
        include_reference_image: bool = True,
    ) -> dict[str, Any] | None:
        """Build a Tier 5 ``TrackSet`` / ``TrackCircuitGraph`` JSON payload from the last solve."""
        if self._last_result is None or not self._last_result.pieces:
            return None
        ref_path = self._reference_image_path if include_reference_image else None
        return self._last_result.to_track_set_dict(
            name=name,
            space_underlay_path=self._space_underlay_path,
            reference_image_path=ref_path,
        )
