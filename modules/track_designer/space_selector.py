"""Space boundary underlay loader, collision geometry, and toolbar selector widget."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import QComboBox, QFileDialog, QWidget

from moduslot.core import paths
from moduslot.core.config import get_config_manager
from moduslot.core.i18n import get_i18n
from moduslot.core.logger import get_logger
from moduslot.ui.icons import IconManager, get_icon_manager

_logger = get_logger("modules.track_designer.space_selector")

SPACE_SELECTOR_MIN_WIDTH_PX = 160
NONE_UNDERLAY_LABEL = "None (No Underlay)"
OPEN_SPACE_FILE_LABEL = "Open Space File..."
RECENT_SPACES_HEADER = "--- Recent Spaces ---"
OPEN_SPACE_FILE_SENTINEL = "__open_space_file__"
RECENT_HEADER_SENTINEL = "__recent_spaces_header__"


@dataclass(frozen=True)
class SpaceUnderlayData:
    """Loaded room/table boundary geometry for rendering under Track Designer pieces."""

    name: str
    path: Path
    outer_polygons: tuple[tuple[tuple[float, float], ...], ...]
    hole_polygons: tuple[tuple[tuple[float, float], ...], ...]

    @property
    def is_valid(self) -> bool:
        """Return True when at least one outer boundary polygon is present."""
        return bool(self.outer_polygons)


def _point_in_polygon(
    px: float,
    py: float,
    polygon: tuple[tuple[float, float], ...],
) -> bool:
    """Return True when ``(px, py)`` lies inside or on the boundary of ``polygon``."""
    n = len(polygon)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if abs(px - xi) < 1e-6 and abs(py - yi) < 1e-6:
            return True
        if (yi > py) != (yj > py):
            x_intersect = (xj - xi) * (py - yi) / (yj - yi) + xi
            if px <= x_intersect + 1e-6:
                inside = not inside
        j = i
    return inside


def _polygon_area(polygon: list[tuple[float, float]]) -> float:
    """Return unsigned shoelace area for a 2D polygon."""
    n = len(polygon)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def _discretize_arc_segment(
    p_a: tuple[float, float],
    p_b: tuple[float, float],
    bow_offset: float,
    steps: int = 24,
) -> list[tuple[float, float]]:
    """Discretize a straight or symmetrical circular-arc Space segment into points."""
    ax, ay = p_a
    bx, by = p_b
    chord_len = math.hypot(bx - ax, by - ay)
    if abs(bow_offset) <= 1e-6 or chord_len <= 1e-6:
        return [p_a, p_b]

    # Unit normal perpendicular to chord AB
    nx = -(by - ay) / chord_len
    ny = (bx - ax) / chord_len
    mid_x = (ax + bx) * 0.5
    mid_y = (ay + by) * 0.5

    h = abs(bow_offset)
    sign = 1.0 if bow_offset >= 0.0 else -1.0
    radius = (h * 0.5) + (chord_len * chord_len) / (8.0 * h)
    # Center lies along -sign * normal from midpoint at distance (radius - h)
    cx = mid_x - sign * nx * (radius - h)
    cy = mid_y - sign * ny * (radius - h)

    start_angle = math.atan2(ay - cy, ax - cx)
    end_angle = math.atan2(by - cy, bx - cx)
    mid_target_x = mid_x + nx * bow_offset
    mid_target_y = mid_y + ny * bow_offset
    mid_angle = math.atan2(mid_target_y - cy, mid_target_x - cx)

    # Choose sweep direction passing through mid_angle
    ccw_sweep = (end_angle - start_angle) % (2.0 * math.pi)
    ccw_mid = (mid_angle - start_angle) % (2.0 * math.pi)
    sweep = ccw_sweep if ccw_mid <= ccw_sweep + 1e-6 else -(2.0 * math.pi - ccw_sweep)

    pts: list[tuple[float, float]] = []
    count = max(4, steps)
    for idx in range(count + 1):
        ang = start_angle + sweep * (idx / count)
        pts.append((cx + radius * math.cos(ang), cy + radius * math.sin(ang)))
    return pts


def _extract_loops_from_space_dict(
    data: dict[str, Any],
) -> tuple[list[tuple[tuple[float, float], ...]], list[tuple[tuple[float, float], ...]]]:
    """Reconstruct closed outer and hole boundary polygons from a Space JSON payload."""
    handles: dict[str, tuple[float, float]] = {}
    for raw_h in data.get("handles", []):
        if not isinstance(raw_h, dict):
            continue
        hid = str(raw_h.get("id", "")).strip()
        pos = raw_h.get("position", {})
        if hid and isinstance(pos, dict) and "x" in pos and "y" in pos:
            handles[hid] = (float(pos["x"]), float(pos["y"]))

    segments: dict[str, dict[str, Any]] = {}
    adjacency: dict[str, list[str]] = {hid: [] for hid in handles}
    for raw_s in data.get("segments", []):
        if not isinstance(raw_s, dict):
            continue
        sid = str(raw_s.get("id", "")).strip()
        ha = str(raw_s.get("handle_a_id", "")).strip()
        hb = str(raw_s.get("handle_b_id", "")).strip()
        if sid and ha in handles and hb in handles and ha != hb:
            segments[sid] = raw_s
            adjacency[ha].append(sid)
            adjacency[hb].append(sid)

    visited_segments: set[str] = set()
    closed_polygons: list[list[tuple[float, float]]] = []

    for start_sid, start_seg in segments.items():
        if start_sid in visited_segments:
            continue
        start_h = str(start_seg["handle_a_id"])
        curr_h = start_h
        curr_sid: str | None = start_sid
        poly: list[tuple[float, float]] = []
        closed = False

        while curr_sid is not None and curr_sid not in visited_segments:
            visited_segments.add(curr_sid)
            seg = segments[curr_sid]
            ha = str(seg["handle_a_id"])
            hb = str(seg["handle_b_id"])
            is_curve = bool(seg.get("is_curve", False))
            bow = float(seg.get("bow_offset", 0.0)) if is_curve else 0.0

            if curr_h == ha:
                next_h = hb
                seg_pts = _discretize_arc_segment(handles[ha], handles[hb], bow)
            else:
                next_h = ha
                seg_pts = _discretize_arc_segment(handles[hb], handles[ha], -bow)

            if poly:
                poly.extend(seg_pts[1:])
            else:
                poly.extend(seg_pts)

            curr_h = next_h
            if curr_h == start_h:
                closed = True
                break
            next_candidates = [
                sid for sid in adjacency.get(curr_h, []) if sid not in visited_segments
            ]
            curr_sid = next_candidates[0] if next_candidates else None

        if closed and len(poly) >= 3:
            if poly[0] == poly[-1]:
                poly.pop()
            if len(poly) >= 3:
                closed_polygons.append(poly)

    if not closed_polygons:
        return [], []

    # Sort descending by area; polygons enclosed inside a larger polygon are holes
    closed_polygons.sort(key=_polygon_area, reverse=True)
    outer: list[tuple[tuple[float, float], ...]] = []
    holes: list[tuple[tuple[float, float], ...]] = []

    for poly in closed_polygons:
        poly_tuple = tuple(poly)
        sample = poly_tuple[0]
        enclosing_count = sum(
            1 for existing in outer if _point_in_polygon(sample[0], sample[1], existing)
        )
        if enclosing_count % 2 == 1:
            holes.append(poly_tuple)
        else:
            outer.append(poly_tuple)

    return outer, holes


def load_space_underlay(path: Path) -> SpaceUnderlayData | None:
    """Load a Space JSON document from ``path`` into a ``SpaceUnderlayData`` instance."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _logger.warning("Failed to load space underlay %s: %s", path, exc)
        return None
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name", "")).strip() or path.stem
    outer, holes = _extract_loops_from_space_dict(raw)
    return SpaceUnderlayData(
        name=name,
        path=path,
        outer_polygons=tuple(outer),
        hole_polygons=tuple(holes),
    )


def point_inside_space(x: float, y: float, underlay: SpaceUnderlayData) -> bool:
    """Return True when ``(x, y)`` lies inside an outer Space loop and outside all holes."""
    if not underlay.outer_polygons:
        return True
    inside_outer = any(_point_in_polygon(x, y, poly) for poly in underlay.outer_polygons)
    if not inside_outer:
        return False
    return not any(_point_in_polygon(x, y, hole) for hole in underlay.hole_polygons)


def _space_display_name(json_path: Path) -> str:
    """Return a clean human-readable display label for a Space JSON file."""
    display_name = json_path.stem
    if display_name.endswith(".space"):
        display_name = display_name[: -len(".space")]
    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            candidate = str(raw.get("name", "")).strip()
            if candidate:
                display_name = candidate
    except (OSError, json.JSONDecodeError):
        pass
    return display_name


def discover_space_files(spaces_dir: Path | None = None) -> list[tuple[str, Path]]:
    """Scan ``~/.moduslot/documents/spaces/`` and return sorted ``(name, path)`` pairs."""
    directory = spaces_dir if spaces_dir is not None else paths.get_spaces_dir()
    if not directory.is_dir():
        return []
    supported_suffixes = {".msspace", ".json", ".sfspace"}
    entries: list[tuple[str, Path]] = []
    for space_path in sorted(directory.iterdir()):
        if not space_path.is_file() or space_path.suffix.lower() not in supported_suffixes:
            continue
        entries.append((_space_display_name(space_path), space_path))
    entries.sort(key=lambda item: item[0].lower())
    return entries


class SpaceUnderlaySelector(QComboBox):
    """Toolbar ``QComboBox`` for selecting a recent Space or loading any Space JSON file."""

    space_selected = Signal(object)

    def __init__(
        self,
        *,
        spaces_dir: Path | None = None,
        icon_manager: IconManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SpaceUnderlaySelector")
        self.setMinimumWidth(SPACE_SELECTOR_MIN_WIDTH_PX)
        self.setToolTip("Select a recent Space underlay or open a Space JSON file")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._spaces_dir = spaces_dir
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._recent_paths: list[Path] = []
        self._active_space_path: Path | None = None
        self._icon_manager.icons_updated.connect(self.refresh_icons)

        self.currentIndexChanged.connect(self._on_index_changed)
        self.refresh_spaces()

    @property
    def selected_space_path(self) -> Path | None:
        """Return the ``Path`` of the currently selected Space JSON, or ``None``."""
        data = self.currentData()
        if (
            isinstance(data, str)
            and data.strip()
            and data not in {OPEN_SPACE_FILE_SENTINEL, RECENT_HEADER_SENTINEL}
        ):
            return Path(data)
        return None

    def _space_icon(self):
        return self._icon_manager.get_icon(
            "vector-polygon",
            color_token="text-primary",
            size=QSize(16, 16),
        )

    def _open_file_icon(self):
        return self._icon_manager.get_icon(
            "file_open",
            color_token="text-primary",
            size=QSize(16, 16),
        )

    def _collect_recent_entries(self) -> list[tuple[str, Path]]:
        """Merge user-opened recent spaces, Spaces MRU history, and saved space files."""
        seen: set[Path] = set()
        entries: list[tuple[str, Path]] = []

        def _append_path(candidate: Path) -> None:
            resolved = candidate.resolve()
            if resolved in seen or not candidate.is_file():
                return
            seen.add(resolved)
            entries.append((_space_display_name(candidate), candidate))

        for recent_path in self._recent_paths:
            _append_path(recent_path)

        if self._spaces_dir is None:
            raw_recent = get_config_manager().get("spaces", "recent_files", [])
            if isinstance(raw_recent, list):
                for raw in raw_recent:
                    if isinstance(raw, str) and raw.strip():
                        _append_path(Path(raw))

        for _name, json_path in discover_space_files(self._spaces_dir):
            _append_path(json_path)

        return entries

    def _add_disabled_header(self, label: str) -> None:
        self.addItem(label, RECENT_HEADER_SENTINEL)
        model = self.model()
        if isinstance(model, QStandardItemModel):
            item = model.item(self.count() - 1)
            if item is not None:
                item.setFlags(Qt.ItemFlag.NoItemFlags)

    def refresh_icons(self) -> None:
        """Re-tint combo box icons when the active ModuSlot theme changes."""
        if not shiboken6.isValid(self):
            return
        space_icon = self._space_icon()
        open_icon = self._open_file_icon()
        for idx in range(self.count()):
            data = self.itemData(idx)
            if data == RECENT_HEADER_SENTINEL:
                continue
            if data == OPEN_SPACE_FILE_SENTINEL:
                self.setItemIcon(idx, open_icon)
            else:
                self.setItemIcon(idx, space_icon)

    def refresh_spaces(self) -> None:
        """Populate None, Open Space File..., separator header, and recent Space entries."""
        prev_path = self._active_space_path
        space_icon = self._space_icon()
        open_icon = self._open_file_icon()
        i18n = get_i18n()

        self.blockSignals(True)
        self.clear()
        self.addItem(
            space_icon,
            i18n.tr("track_designer.space_selector.none", default=NONE_UNDERLAY_LABEL),
            None,
        )
        self.addItem(
            open_icon,
            i18n.tr("track_designer.space_selector.open_file", default=OPEN_SPACE_FILE_LABEL),
            OPEN_SPACE_FILE_SENTINEL,
        )

        recent_entries = self._collect_recent_entries()
        if recent_entries:
            self._add_disabled_header(
                i18n.tr("track_designer.space_selector.recent_header", default=RECENT_SPACES_HEADER)
            )
            for name, json_path in recent_entries:
                self.addItem(space_icon, name, str(json_path))

        restored_idx = 0
        if prev_path is not None:
            found = self.findData(str(prev_path))
            if found >= 0:
                restored_idx = found
            else:
                self._active_space_path = None
        self.setCurrentIndex(restored_idx)
        self.blockSignals(False)

    def add_recent_space(self, space_path: Path) -> None:
        """Register ``space_path`` at the top of the selector's recent spaces list."""
        resolved = space_path.resolve()
        self._recent_paths = [p for p in self._recent_paths if p.resolve() != resolved]
        self._recent_paths.insert(0, space_path)

    def select_space_path(self, space_path: Path | None, *, emit: bool = False) -> bool:
        """Programmatically select ``space_path`` (or ``None``) in the dropdown."""
        if space_path is None:
            self._active_space_path = None
            self.blockSignals(True)
            self.setCurrentIndex(0)
            self.blockSignals(False)
            if emit:
                self.space_selected.emit(None)
            return True

        if not space_path.is_file():
            return False

        self.add_recent_space(space_path)
        self._active_space_path = space_path
        self.refresh_spaces()
        idx = self.findData(str(space_path))
        if idx >= 0:
            self.blockSignals(True)
            self.setCurrentIndex(idx)
            self.blockSignals(False)
        if emit:
            self.space_selected.emit(space_path)
        return True

    def open_space_file_dialog(self) -> Path | None:
        """Open a native file dialog to pick any Space JSON file from disk."""
        start_dir = self._spaces_dir if self._spaces_dir is not None else paths.get_spaces_dir()
        i18n = get_i18n()
        selected, _ = QFileDialog.getOpenFileName(
            self,
            i18n.tr("track_designer.space_selector.dialog_title", default="Select Space File"),
            str(start_dir),
            "Space Files (*.msspace *.json *.sfspace *.space.json);;All Files (*)",
        )
        if not selected:
            return None
        chosen = Path(selected)
        self.select_space_path(chosen, emit=True)
        return chosen

    def _restore_active_index(self) -> None:
        """Restore the combo box visual selection to ``_active_space_path`` without emitting."""
        self.blockSignals(True)
        target_idx = 0
        if self._active_space_path is not None:
            found = self.findData(str(self._active_space_path))
            if found >= 0:
                target_idx = found
        self.setCurrentIndex(target_idx)
        self.blockSignals(False)

    def _on_index_changed(self, index: int) -> None:
        data = self.itemData(index)
        if data == RECENT_HEADER_SENTINEL:
            self._restore_active_index()
            return
        if data == OPEN_SPACE_FILE_SENTINEL:
            chosen = self.open_space_file_dialog()
            if chosen is None:
                self._restore_active_index()
            return
        if isinstance(data, str) and data.strip():
            self._active_space_path = Path(data)
            self.space_selected.emit(self._active_space_path)
            return
        self._active_space_path = None
        self.space_selected.emit(None)


SpaceUnderlaySelectorWidget = SpaceUnderlaySelector
