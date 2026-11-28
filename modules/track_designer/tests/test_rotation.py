"""Tests for canvas rotation handle (15 deg snap vs Shift free) and properties panel preview."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.rotation_handle import (
    compute_orbit_angle_deg,
    snap_rotation_angle,
)
from modules.track_designer.view import TrackDesignerView


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_snap_rotation_angle_15_deg_vs_shift_free() -> None:
    """Default rotation snaps to 15-degree increments; Shift free rotation preserves precision."""
    assert snap_rotation_angle(7.0, free_rotation=False) == pytest.approx(0.0)
    assert snap_rotation_angle(8.0, free_rotation=False) == pytest.approx(15.0)
    assert snap_rotation_angle(37.4, free_rotation=False) == pytest.approx(30.0)
    assert snap_rotation_angle(37.6, free_rotation=False) == pytest.approx(45.0)
    assert snap_rotation_angle(37.4, free_rotation=True) == pytest.approx(37.4)

    pivot = QPointF(0.0, 0.0)
    start = QPointF(0.0, -100.0)
    # 22 degrees clockwise from -Y axis
    rad = math.radians(-90.0 + 22.0)
    cur = QPointF(100.0 * math.cos(rad), 100.0 * math.sin(rad))
    assert compute_orbit_angle_deg(pivot, start, cur, free_rotation=False) == pytest.approx(15.0)
    assert compute_orbit_angle_deg(pivot, start, cur, free_rotation=True) == pytest.approx(
        22.0, abs=1e-4
    )


def test_canvas_rotation_handle_drag_snaps_15_deg_and_shift_free(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging the rotation handle snaps to 15 deg by default and rotates freely with Shift."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    view.resize(900, 700)
    qtbot.addWidget(view)
    view.show()
    qtbot.waitExposed(view)

    piece = engine.place_at_track_head("20509")
    assert piece is not None
    view.canvas.zoom_to_fit()

    geom = view.canvas.get_rotation_handle_geometry()
    assert geom is not None

    # Drag handle ~40 degrees clockwise without Shift -> snaps to 45 deg
    start_vp = QPointF(view.canvas.mapFromScene(geom.handle_center))
    radius = math.hypot(
        geom.handle_center.x() - geom.pivot.x(),
        geom.handle_center.y() - geom.pivot.y(),
    )
    target_rad = math.radians(-90.0 + 40.0)
    target_scene = QPointF(
        geom.pivot.x() + radius * math.cos(target_rad),
        geom.pivot.y() + radius * math.sin(target_rad),
    )
    end_vp = QPointF(view.canvas.mapFromScene(target_scene))

    view.canvas.mousePressEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            start_vp,
            start_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    view.canvas.mouseMoveEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseMove,
            end_vp,
            end_vp,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert view.canvas.rotation_preview_delta_deg == pytest.approx(45.0)
    assert not view.canvas.grab().isNull()

    view.canvas.mouseReleaseEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            end_vp,
            end_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )

    rotated = engine.graph.get_piece(piece.instance_id)
    assert rotated is not None
    assert rotated.rotation_deg == pytest.approx(45.0, abs=1e-4)

    # Now drag with Shift held by ~7 degrees -> free rotation (not snapped to 0 or 15)
    geom2 = view.canvas.get_rotation_handle_geometry()
    assert geom2 is not None
    start_vp2 = QPointF(view.canvas.mapFromScene(geom2.handle_center))
    radius2 = math.hypot(
        geom2.handle_center.x() - geom2.pivot.x(),
        geom2.handle_center.y() - geom2.pivot.y(),
    )
    free_rad = math.radians(-90.0 + 7.0)
    free_scene = QPointF(
        geom2.pivot.x() + radius2 * math.cos(free_rad),
        geom2.pivot.y() + radius2 * math.sin(free_rad),
    )
    end_vp2 = QPointF(view.canvas.mapFromScene(free_scene))

    view.canvas.mousePressEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            start_vp2,
            start_vp2,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )
    view.canvas.mouseMoveEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseMove,
            end_vp2,
            end_vp2,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )
    assert view.canvas.rotation_preview_delta_deg is not None
    assert 4.0 < view.canvas.rotation_preview_delta_deg < 11.0
    view.canvas.mouseReleaseEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            end_vp2,
            end_vp2,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )
    rotated2 = engine.graph.get_piece(piece.instance_id)
    assert rotated2 is not None
    assert 49.0 < rotated2.rotation_deg < 56.0


def test_properties_panel_ghost_preview_and_apply_confirmation(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Editing Rotation Angle in Properties renders ghost preview and commits only on Apply."""
    engine = _make_engine(tmp_path)
    view = TrackDesignerView(engine=engine)
    view.resize(900, 700)
    qtbot.addWidget(view)
    view.show()

    piece = engine.place_at_track_head("20509")
    assert piece is not None
    assert piece.rotation_deg == pytest.approx(0.0)

    panel = view.properties_panel
    assert panel.rotation_spinbox.isEnabled() is True
    assert panel.apply_button.isEnabled() is True

    # Scrubbing/typing updates ghost preview WITHOUT mutating piece yet
    panel.rotation_spinbox.setValue(30.0)
    assert view.canvas.rotation_preview_delta_deg == pytest.approx(30.0)
    uncommitted = engine.graph.get_piece(piece.instance_id)
    assert uncommitted is not None
    assert uncommitted.rotation_deg == pytest.approx(0.0)

    # Clicking Apply commits rotation onto QUndoStack and clears ghost preview
    panel.apply_button.click()
    assert view.canvas.rotation_preview_delta_deg is None
    committed = engine.graph.get_piece(piece.instance_id)
    assert committed is not None
    assert committed.rotation_deg == pytest.approx(30.0, abs=1e-4)
    assert view.undo_stack.canUndo() is True
