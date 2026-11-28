"""Tests for rubber-band IntersectsItemShape selection and double-click BFS island grouping."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_rubber_band_selection_uses_intersects_item_shape_and_shift_toggle(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging a rubber-band box selects any piece whose Layer 1 polygon it merely touches."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    # Piece 1: x in [0, 198], y in [0, 345]
    # Piece 2: x in [400, 598], y in [0, 345]
    p1 = engine.place_at_position("20509", 0.0, 0.0, snap=False)
    p2 = engine.place_at_position("20509", 400.0, 0.0, snap=False)
    assert p1 is not None and p2 is not None
    engine.select_piece(None)

    # Drag a small rubber-band box from (-50, 100) to (30, 150) -> only touches edge of p1!
    start_vp = QPointF(canvas.mapFromScene(QPointF(-50.0, 100.0)))
    end_vp = QPointF(canvas.mapFromScene(QPointF(30.0, 150.0)))

    canvas.mousePressEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            start_vp,
            start_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    canvas.mouseMoveEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseMove,
            end_vp,
            end_vp,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    # Paint while rubber-band is active
    assert not canvas.grab().isNull()

    canvas.mouseReleaseEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            end_vp,
            end_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )

    assert engine.selected_piece_ids == frozenset({p1.instance_id})

    # Hold Shift and rubber-band touch p2 -> union selection contains both p1 and p2
    s2_vp = QPointF(canvas.mapFromScene(QPointF(350.0, 100.0)))
    e2_vp = QPointF(canvas.mapFromScene(QPointF(420.0, 150.0)))
    canvas.mousePressEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            s2_vp,
            s2_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )
    canvas.mouseMoveEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseMove,
            e2_vp,
            e2_vp,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )
    canvas.mouseReleaseEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            e2_vp,
            e2_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ShiftModifier,
        )
    )

    assert engine.selected_piece_ids == frozenset({p1.instance_id, p2.instance_id})


def test_double_click_bfs_selects_full_connected_track_island(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Double-clicking any track piece selects all pieces connected to it via Layer 2 ports."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    # Island A: 3 connected pieces
    a1 = engine.place_at_track_head("20509")
    a2 = engine.place_at_track_head("20509")
    a3 = engine.place_at_track_head("20571")
    # Island B: 1 disconnected piece
    b1 = engine.place_at_position("20509", 1200.0, 0.0, snap=False)
    assert a1 is not None and a2 is not None and a3 is not None and b1 is not None

    engine.select_piece(None)
    dbl_vp = QPointF(canvas.mapFromScene(QPointF(99.0, 172.5)))
    canvas.mouseDoubleClickEvent(
        QMouseEvent(
            QMouseEvent.Type.MouseButtonDblClick,
            dbl_vp,
            dbl_vp,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )

    assert engine.selected_piece_ids == frozenset({a1.instance_id, a2.instance_id, a3.instance_id})
    assert b1.instance_id not in engine.selected_piece_ids
