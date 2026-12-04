"""Tests for native .mssketch persistence, dirty tracking, and Open Recent menu."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot

from modules.sketcher.engine import SketcherEngine
from modules.sketcher.storage import (
    SKETCH_FORMAT_VERSION,
    RecentSketchesManager,
    SketchDocument,
    load_sketch_document,
    save_sketch_document,
)
from modules.sketcher.view import SketcherView
from moduslot.core.config import ConfigManager


def test_mssketch_save_load_dirty_tracking_and_recent_files(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Save/load .mssketch round-trips stroke/space/system, tracks dirty state & recent list."""
    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.load_config()

    space_file = tmp_path / "table.json"
    space_file.write_text(
        json.dumps(
            {
                "name": "Table",
                "outer_polygons": [[[0.0, 0.0], [2000.0, 0.0], [2000.0, 1000.0], [0.0, 1000.0]]],
            }
        ),
        encoding="utf-8",
    )

    engine = SketcherEngine(config_manager=cfg)
    view = SketcherView(engine=engine, config_manager=cfg)
    qtbot.addWidget(view)

    assert view.is_dirty() is False
    assert view.select_space_file(space_file) is True
    stroke = [(0.0, 0.0), (400.0, 0.0), (400.0, 200.0), (0.0, 200.0)]
    view.canvas.set_stroke(stroke, closed=True)
    assert view.is_dirty() is True

    target = tmp_path / "my_circuit"
    saved = view.save_sketch_to_path(target)
    assert saved.suffix == ".mssketch"
    assert saved.is_file()
    assert view.is_dirty() is False
    assert view.get_document_name() == saved.name

    # Verify JSON schema fields
    raw = json.loads(saved.read_text(encoding="utf-8"))
    assert raw["format_version"] == SKETCH_FORMAT_VERSION
    assert raw["space_id"] == "table"
    assert raw["is_closed"] is True
    assert len(raw["stroke_points"]) == 4

    # New sketch clears content and resets document name
    assert view.new_sketch(confirm=False) is True
    assert view.canvas.stroke_points == []
    assert view.get_document_name() is None

    # Open saved .mssketch restores strokes and closed state
    assert view.open_sketch_file(saved) is True
    assert len(view.canvas.stroke_points) == 4
    assert view.canvas.is_loop_closed is True
    assert view.is_dirty() is False

    # Recent files manager tracks MRU and prunes missing files
    recent_mgr = RecentSketchesManager(config_manager=cfg)
    assert saved.resolve() in [p.resolve() for p in recent_mgr.get_recent()]
    recent_mgr.clear_recent()
    assert recent_mgr.get_recent() == []

    # Invalid / missing file returns None gracefully
    assert load_sketch_document(tmp_path / "missing.mssketch") is None
    bad = tmp_path / "corrupt.mssketch"
    bad.write_text("{not json", encoding="utf-8")
    assert load_sketch_document(bad) is None

    # Direct save/load helper round-trip
    doc = SketchDocument(space_id="demo", stroke_points=[(1.0, 2.0)], is_closed=False)
    out = save_sketch_document(doc, tmp_path / "direct.mssketch")
    loaded = load_sketch_document(out)
    assert loaded is not None
    assert loaded.space_id == "demo"

    # Native SpaceDocument parsing in load_space_polygons & saved spaces discovery
    from modules.sketcher.engine import load_space_polygons
    from modules.spaces.models import Point2D, SpaceDocument

    spaces_dir = tmp_path / ".moduslot" / "documents" / "spaces"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    sdoc = SpaceDocument(name="Native Room")
    h1 = sdoc.add_handle(Point2D(0.0, 0.0))
    h2 = sdoc.add_handle(Point2D(2000.0, 0.0))
    h3 = sdoc.add_handle(Point2D(2000.0, 1000.0))
    h4 = sdoc.add_handle(Point2D(0.0, 1000.0))
    sdoc.add_segment(h1.id, h2.id)
    sdoc.add_segment(h2.id, h3.id)
    sdoc.add_segment(h3.id, h4.id)
    sdoc.add_segment(h4.id, h1.id)
    native_file = spaces_dir / "native_room.json"
    native_file.write_text(json.dumps(sdoc.to_dict()), encoding="utf-8")

    parsed = load_space_polygons(native_file)
    assert parsed is not None
    assert parsed[0] == "Native Room"
    assert len(parsed[1]) == 1
    assert load_space_polygons(tmp_path / "missing.json") is None
    assert len(engine.list_saved_spaces()) == 1
    view.refresh_spaces_selector()
    assert view.toolbar.space_combo.count() >= 2

    # Selecting native_room unlocks drawing, then "None / No Space" re-locks it
    view.toolbar.space_combo.setCurrentIndex(1)
    assert view.canvas.is_drawing_unlocked is True
    view.toolbar.space_combo.setCurrentIndex(0)
    assert view.canvas.is_drawing_unlocked is False
    view.toolbar.space_combo.setCurrentIndex(1)
    assert view.canvas.is_drawing_unlocked is True

    # Fallback catalog queries without parts_engine
    assert len(engine.get_brands()) >= 3
    assert len(engine.get_systems("afx")) >= 1
    assert len(engine.get_systems()) >= 4

    # Save to existing path directly & handle missing open_sketch_file
    view.canvas.set_stroke(stroke, closed=True)
    assert view.save_sketch() is not None
    assert view.open_sketch_file(tmp_path / "nonexistent.mssketch") is False

    # Exercise mocked File dialogs (open_sketch_dialog, save_sketch_as_dialog, new_sketch confirm)
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_kw: (str(saved), ""))
    assert view.open_sketch_dialog() is True
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_kw: ("", ""))
    assert view.open_sketch_dialog() is False

    save_as_target = tmp_path / "saved_as.mssketch"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *_a, **_kw: (str(save_as_target), "")
    )
    assert view.save_sketch_as_dialog() == save_as_target
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_kw: ("", ""))
    assert view.save_sketch_as_dialog() is None

    view.canvas.set_stroke(stroke, closed=True)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.No)
    assert view.new_sketch(confirm=True) is False
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes)
    assert view.new_sketch(confirm=True) is True
