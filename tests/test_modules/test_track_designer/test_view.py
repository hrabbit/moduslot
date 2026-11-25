"""UI and integration tests for TrackDesignerView, snapping canvas, dock, and module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QWheelEvent
from PySide6.QtWidgets import QGraphicsView
from pytestqt.qtbot import QtBot

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.models import TrackPieceType
from modules.track_designer.module import TrackDesignerModule
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.base import BaseEngine, ModuleMetadata


def _make_metadata() -> ModuleMetadata:
    manifest_path = Path("modules/track_designer/module.json")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    return ModuleMetadata(**raw)


def test_module_manifest_and_instantiation(qtbot: QtBot) -> None:
    metadata = _make_metadata()
    assert metadata.id == "track_designer"
    assert metadata.entry_point == "modules.track_designer.module:TrackDesignerModule"

    module = TrackDesignerModule(metadata)
    engine = module.create_engine()
    assert isinstance(engine, TrackDesignerEngine)

    view = module.create_view(engine)
    qtbot.addWidget(view)
    assert isinstance(view, TrackDesignerView)
    assert view.engine is engine

    with pytest.raises(TypeError, match="Expected TrackDesignerEngine"):
        module.create_view(BaseEngine())


def test_view_ribbon_actions_and_dock_updates(qtbot: QtBot) -> None:
    engine = TrackDesignerEngine()
    view = TrackDesignerView(engine)
    qtbot.addWidget(view)

    actions = view.get_ribbon_actions()
    assert len(actions) == 9
    assert view.get_dock_widget() is view.properties_panel
    assert view.is_dirty() is False

    # Add two pieces via ribbon catalog action
    p1 = view.add_selected_catalog_piece()
    assert view.is_dirty() is True
    assert view.properties_panel.total_pieces_label.text() == "1"

    view.catalog_combo.setCurrentIndex(2)  # CURVE_R1_45
    p2 = view.add_selected_catalog_piece()
    assert view.properties_panel.total_pieces_label.text() == "2"

    # Toggle pan / select tools
    view.pan_tool_action.trigger()
    assert view.canvas.dragMode() == QGraphicsView.DragMode.ScrollHandDrag
    view.select_tool_action.trigger()
    assert view.canvas.dragMode() == QGraphicsView.DragMode.RubberBandDrag

    # Select item and verify dock reflects piece properties
    item1 = view.scene.get_piece_item(p1)
    assert item1 is not None
    item1.setSelected(True)
    assert view.properties_panel.piece_id_label.text() == p1

    # Rotate selected piece +45° and -45°
    assert view.rotate_selected(45.0) == 1
    piece1 = engine.get_piece(p1)
    assert piece1 is not None and piece1.angle == pytest.approx(45.0)
    assert view.rotate_selected(-45.0) == 1
    piece1_after = engine.get_piece(p1)
    assert piece1_after is not None and piece1_after.angle == pytest.approx(0.0)

    # Delete selected piece
    assert view.delete_selected() == 1
    assert engine.get_piece(p1) is None
    assert engine.get_piece(p2) is not None
    assert view.properties_panel.piece_id_label.text() == "None"

    # Run validation and clear all
    validation = view.run_validation()
    assert validation["is_closed_loop"] is False
    assert "Open Loop" in view.properties_panel.loop_status_label.text()

    view.clear_all()
    assert view.properties_panel.total_pieces_label.text() == "0"


def test_scene_magnetic_snapping_rendering_and_zoom(qtbot: QtBot) -> None:
    engine = TrackDesignerEngine()
    view = TrackDesignerView(engine)
    qtbot.addWidget(view)

    view.scene.grid_spacing_mm = 100.0
    assert view.scene.grid_spacing_mm == 100.0
    view.scene.snap_threshold_mm = 25.0
    assert view.scene.snap_threshold_mm == 25.0

    p1 = engine.add_piece(TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0)
    p2 = engine.add_piece(TrackPieceType.CROSSOVER, 355.0, 5.0, 5.0)
    p3 = engine.add_piece(TrackPieceType.CURVE_R1_45, 800.0, 200.0, 0.0)

    # Trigger snap commit for p2 onto p1
    snap = view.scene.commit_item_move(p2)
    assert snap is not None
    assert snap["target_piece_id"] == p1
    moved_p2 = engine.get_piece(p2)
    assert moved_p2 is not None
    assert moved_p2.x == pytest.approx(345.0, abs=0.1)
    assert moved_p2.y == pytest.approx(0.0, abs=0.1)
    assert 0 in moved_p2.connections

    # Commit non-snapping move for p3
    item3 = view.scene.get_piece_item(p3)
    assert item3 is not None
    item3.setPos(900.0, 300.0)
    assert view.scene.commit_item_move(p3) is None
    piece3 = engine.get_piece(p3)
    assert piece3 is not None and piece3.x == pytest.approx(900.0, abs=0.1)

    # Exercise custom QGraphicsScene.drawBackground and TrackPieceItem.paint
    image = QImage(300, 300, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    view.scene.render(painter)
    painter.end()

    # Exercise wheel zooming and reset
    wheel_in = QWheelEvent(
        QPointF(10.0, 10.0),
        QPointF(10.0, 10.0),
        QPoint(0, 0),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    view.canvas.wheelEvent(wheel_in)
    assert view.canvas.zoom_factor > 1.0

    wheel_out = QWheelEvent(
        QPointF(10.0, 10.0),
        QPointF(10.0, 10.0),
        QPoint(0, 0),
        QPoint(0, -120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    view.canvas.wheelEvent(wheel_out)
    assert view.canvas.zoom_factor == pytest.approx(1.0, abs=0.05)

    view.canvas.reset_zoom()
    assert view.canvas.zoom_factor == 1.0


def test_document_save_load_and_dirty_state(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    del isolated_runtime_root
    engine = TrackDesignerEngine()
    view = TrackDesignerView(engine)
    qtbot.addWidget(view)

    tracks_dir = view.default_tracks_dir()
    assert tracks_dir.is_dir()
    assert tracks_dir.name == "tracks"

    doc_path = tracks_dir / "oval_test.json"
    view.add_selected_catalog_piece()
    assert view.is_dirty() is True

    assert view.save_document(doc_path) is True
    assert view.is_dirty() is False
    assert doc_path.is_file()

    # Modify again -> dirty
    view.add_selected_catalog_piece()
    assert view.is_dirty() is True

    # Load saved file -> restores 1 piece and clears dirty
    assert view.load_document(doc_path) is True
    assert view.is_dirty() is False
    assert len(engine.get_all_pieces()) == 1

    # Error handling for malformed or missing files
    bad_json = tracks_dir / "bad.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    assert view.load_document(bad_json) is False

    non_dict = tracks_dir / "list.json"
    non_dict.write_text("[1, 2, 3]", encoding="utf-8")
    assert view.load_document(non_dict) is False

    assert view.load_document(tracks_dir / "missing.json") is False
