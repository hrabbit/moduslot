"""UI tests verifying SnapIndicatorItem positions strictly match Layer 2 SlotTerminals."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QUndoStack
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.placement import get_port_spec
from modules.track_designer.snap_indicator import SnapIndicatorItem


def _make_engine(tmp_path: Path) -> TrackDesignerEngine:
    parts_engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    parts_engine.reload_catalog()
    return TrackDesignerEngine(parts_engine=parts_engine)


def test_snap_indicators_match_slot_terminals_and_never_port_origin(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """SnapIndicatorItems render strictly at SlotTerminal world positions, never roadbed centers."""
    engine = _make_engine(tmp_path)
    canvas = TrackCanvas(engine=engine)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    straight = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    assert straight is not None
    straight_def = engine.get_part_definition("C8205")
    assert straight_def is not None
    port_b = get_port_spec(straight_def, "PORT_B")
    assert port_b is not None

    port_origin_world = straight.world_point(*port_b.position)  # (0.0, 350.0)
    term_l0_world = straight.world_point(*port_b.terminals[0][2])  # (-39.0, 350.0)
    term_l1_world = straight.world_point(*port_b.terminals[1][2])  # (+39.0, 350.0)

    # 1. Single-lane C7014 (CA) dragged near Lane 0 -> exactly 1 SnapIndicatorItem at L0
    engine.set_drag_ghost("C7014 (CA)", -35.0, 350.0)
    indicators = canvas.snap_indicator_items
    assert len(indicators) == 1
    assert isinstance(indicators[0], SnapIndicatorItem)
    assert indicators[0].scenePos().x() == pytest.approx(term_l0_world[0], abs=1e-5)
    assert indicators[0].scenePos().y() == pytest.approx(term_l0_world[1], abs=1e-5)
    assert indicators[0].terminal_id == "PORT_B_L0"
    assert indicators[0].port_id == "PORT_B"
    assert indicators[0].instance_id == straight.instance_id
    # Never at port origin / roadbed midpoint
    assert (indicators[0].scenePos().x(), indicators[0].scenePos().y()) != port_origin_world
    assert not canvas.grab().isNull()

    # 2. Single-lane C7014 (CA) dragged near Lane 1 -> exactly 1 SnapIndicatorItem at L1
    engine.set_drag_ghost("C7014 (CA)", 35.0, 350.0)
    indicators = canvas.snap_indicator_items
    assert len(indicators) == 1
    assert indicators[0].scenePos().x() == pytest.approx(term_l1_world[0], abs=1e-5)
    assert indicators[0].scenePos().y() == pytest.approx(term_l1_world[1], abs=1e-5)
    assert indicators[0].terminal_id == "PORT_B_L1"
    assert (indicators[0].scenePos().x(), indicators[0].scenePos().y()) != port_origin_world

    # 3. Single-lane C7014 (CA) dragged dead center at roadbed midpoint -> 0 indicators!
    engine.set_drag_ghost("C7014 (CA)", port_origin_world[0], port_origin_world[1])
    assert canvas.snap_indicator_items == []

    # 4. Dual-lane C8205 dragged centered -> exactly 2 SnapIndicatorItems at L0 and L1
    engine.set_drag_ghost("C8205", 0.0, 350.0)
    indicators = canvas.snap_indicator_items
    assert len(indicators) == 2
    positions = sorted((round(i.scenePos().x(), 3), round(i.scenePos().y(), 3)) for i in indicators)
    assert positions == [(-39.0, 350.0), (39.0, 350.0)]
    for item in indicators:
        assert (item.scenePos().x(), item.scenePos().y()) != port_origin_world
    assert not canvas.grab().isNull()

    # 5. Clearing ghost clears all SnapIndicatorItems from scene
    engine.clear_ghost_candidate()
    assert canvas.snap_indicator_items == []


def test_canvas_piece_drag_shows_terminal_snap_indicators_and_clears_on_release(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """Dragging a placed piece into snap range populates SnapIndicatorItems and clears on drop."""
    engine = _make_engine(tmp_path)
    undo_stack = QUndoStack()
    canvas = TrackCanvas(engine=engine, undo_stack=undo_stack)
    canvas.resize(800, 600)
    qtbot.addWidget(canvas)
    canvas.show()
    qtbot.waitExposed(canvas)

    anchor = engine.place_at_position("C8205", 0.0, 0.0, snap=False)
    mover = engine.place_at_position("C8205", -78.0, 410.0, snap=False)
    assert anchor is not None and mover is not None

    engine.select_piece(mover.instance_id)

    # Press on mover and drag up by 55mm so mover.PORT_A_L1 approaches anchor.PORT_B_L0 (-39, 350)
    start_view = QPointF(canvas.mapFromScene(QPointF(-78.0, 550.0)))
    mid_view = QPointF(canvas.mapFromScene(QPointF(-78.0, 495.0)))

    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        start_view,
        start_view,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    move = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        mid_view,
        mid_view,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    release = QMouseEvent(
        QMouseEvent.Type.MouseButtonRelease,
        mid_view,
        mid_view,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )

    canvas.mousePressEvent(press)
    canvas.mouseMoveEvent(move)

    # During offset drag, exactly 1 snap indicator appears at (-39.0, 350.0)
    assert len(canvas.snap_indicator_items) == 1
    ind = canvas.snap_indicator_items[0]
    assert ind.scenePos().x() == pytest.approx(-39.0, abs=1e-5)
    assert ind.scenePos().y() == pytest.approx(350.0, abs=1e-5)
    assert not canvas.grab().isNull()

    # Release commits offset snap and clears indicators
    canvas.mouseReleaseEvent(release)
    assert canvas.snap_indicator_items == []
    assert mover.position[0] == pytest.approx(-78.0, abs=1e-4)
    assert mover.position[1] == pytest.approx(350.0, abs=1e-4)
    assert mover.connected_terminals["PORT_A_L1"] == (anchor.instance_id, "PORT_B", "PORT_B_L0")
    assert undo_stack.count() == 1
