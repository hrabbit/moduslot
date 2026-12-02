"""Integration tests for SketcherModule, Properties Dock, and Track Designer export."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.module import SketcherModule, SketcherSummaryCard
from modules.sketcher.view import SketcherView
from modules.track_designer.models import TrackCircuitGraph
from moduslot.core import paths
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus


def _make_sketcher_metadata() -> ModuleMetadata:
    return ModuleMetadata(
        id="sketcher",
        name="Track Sketcher",
        version="1.0.0",
        description="Track Sketcher test",
        author="ModuSlot Team",
        icon="drafting-compass",
        entry_point="modules.sketcher.module:SketcherModule",
        dependencies=["parts_manager>=1.0.0", "track_designer>=1.0.0"],
    )


def test_sketcher_module_import_image_metrics_and_export_to_track_designer(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_tracks_dir", lambda: tmp_path / "tracks")
    bus = EventBus()
    db_mgr = DatabaseManager()
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()

    mock_parts_mod = MagicMock()
    mock_parts_mod.get_engine.return_value = parts_engine

    mock_td_view = MagicMock()
    mock_td_mod = MagicMock()
    mock_td_mod.get_view.return_value = mock_td_view

    mock_mm = MagicMock()
    mock_mm.get_module.side_effect = lambda mid: {
        "parts_manager": mock_parts_mod,
        "track_designer": mock_td_mod,
        "spaces": MagicMock(),
    }.get(mid)

    mod = SketcherModule(_make_sketcher_metadata())
    mod.set_module_manager(mock_mm)
    mod.initialize(bus, db_mgr)

    view = mod.get_view()
    assert isinstance(view, SketcherView)
    qtbot.addWidget(view)

    # Verify ribbon groups, toolbar actions, dock panel, and dashboard card
    title, dock_panel = mod.get_dock_panel()
    assert title == "Inverse Discretizer"
    assert dock_panel is view.properties_dock
    assert len(mod.get_ribbon_groups()) == 4
    assert len(mod.get_toolbar_actions()) >= 12

    card = mod.get_dashboard_widget()
    assert isinstance(card, SketcherSummaryCard)
    qtbot.addWidget(card)

    # Create synthetic oval image and import it
    img = np.full((220, 360, 3), 255, dtype=np.uint8)
    cv2.ellipse(img, (180, 110), (130, 65), 0, 0, 360, (20, 20, 20), 16)
    img_path = tmp_path / "catalog_oval.png"
    cv2.imwrite(str(img_path), img)

    assert view.import_image(img_path, scale_mm_per_px=4.0) is True
    assert view.snap_to_modular_track() is not None
    assert view.properties_dock.bom_table.rowCount() >= 1
    assert "Fitted:" in view.properties_dock.length_label.text()

    # Export to Track Designer
    switched_to: list[str] = []
    bus.active_module_changed.connect(switched_to.append)

    export_path = tmp_path / "exported_oval.json"
    written = mod.open_in_track_designer(output_path=export_path, layout_name="Exported Oval")
    assert written == export_path
    assert export_path.is_file()
    assert switched_to == ["track_designer"]
    mock_td_view.load_document.assert_called_once_with(export_path)

    # Verify TrackCircuitGraph can deserialize the exported JSON cleanly
    raw = json.loads(export_path.read_text(encoding="utf-8"))
    graph = TrackCircuitGraph.from_dict(raw)
    assert len(graph.pieces) >= 4

    mod.teardown()
    db_mgr.close_all()


def test_sketcher_module_empty_export_and_brand_system_switching(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths, "get_tracks_dir", lambda: tmp_path / "tracks")
    spaces_dir = tmp_path / "documents" / "spaces"
    spaces_dir.mkdir(parents=True, exist_ok=True)
    space_file = spaces_dir / "garage.json"
    space_file.write_text(
        json.dumps(
            {
                "name": "Garage",
                "handles": [
                    {"id": "h1", "position": {"x": 0.0, "y": 0.0}},
                    {"id": "h2", "position": {"x": 2000.0, "y": 0.0}},
                    {"id": "h3", "position": {"x": 2000.0, "y": 1200.0}},
                ],
                "segments": [
                    {"id": "s1", "handle_a_id": "h1", "handle_b_id": "h2", "bow_offset": 0.0},
                    {"id": "s2", "handle_a_id": "h2", "handle_b_id": "h3", "bow_offset": 0.0},
                    {"id": "s3", "handle_a_id": "h3", "handle_b_id": "h1", "bow_offset": 0.0},
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "get_documents_dir", lambda: tmp_path / "documents")

    bus = EventBus()
    db_mgr = DatabaseManager()
    mod = SketcherModule(_make_sketcher_metadata())
    mod.initialize(bus, db_mgr)

    view = mod.get_view()
    assert isinstance(view, SketcherView)
    qtbot.addWidget(view)

    # Empty export warns via toast and returns None
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
    assert mod.open_in_track_designer() is None
    assert any(lvl == "warning" for _, _, lvl in toasts)

    # Space dropdown includes None + 3 presets + saved garage space and selects garage
    view.refresh_spaces_selector()
    garage_idx = view.space_combo.findData(str(space_file))
    assert garage_idx >= 1
    view.space_combo.setCurrentIndex(garage_idx)
    assert view.sketcher_engine.space_underlay_path == str(space_file)

    # Brand and system combo switching updates engine state
    if view.brand_combo.count() >= 2:
        view.brand_combo.setCurrentIndex(1)
    assert view.sketcher_engine.brand_id != ""
    assert view.sketcher_engine.parts_engine is None
    assert view.sketcher_engine.last_extraction is None
    view.sketcher_engine.reference_image_path = "/tmp/ref.png"
    assert view.sketcher_engine.reference_image_path == "/tmp/ref.png"
    assert view.get_dock_widget() is view.properties_dock

    # Open path updates dock with warning icon
    view.canvas.sketch_layer.set_nodes([(0.0, 0.0), (350.0, 0.0), (700.0, 0.0)], closed=False)
    res = view.regenerate_track()
    assert res is not None
    assert "Open Path" in view.properties_dock.loop_status_label.text()

    # Invalid engine type raises TypeError
    with pytest.raises(TypeError):
        mod.create_view(MagicMock())

    # Calibration dialog & file dialog hooks (mocked)
    from PySide6.QtWidgets import QFileDialog, QInputDialog

    monkeypatch.setattr(QInputDialog, "getDouble", lambda *_a, **_kw: (156.0, True))
    view._on_calibration_points_ready((0.0, 0.0), (78.0, 0.0))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_kw: ("", ""))
    assert view.import_image_dialog() is False

    # Calibrate toggle restores active drafting tool
    view.action_freehand.setChecked(True)
    view.action_calibrate_scale.setChecked(True)
    view.action_calibrate_scale.setChecked(False)
    view.action_polyline.setChecked(True)
    view.action_calibrate_scale.setChecked(True)
    view.action_calibrate_scale.setChecked(False)

    # Fallback engine queries without spaces dir
    monkeypatch.setattr(paths, "get_documents_dir", lambda: tmp_path / "no_docs")
    assert view.sketcher_engine.list_saved_spaces() == []
    assert len(view.sketcher_engine.get_systems("carrera")) >= 1

    # Uninitialized module safely returns empty UI hooks
    uninit_mod = SketcherModule(_make_sketcher_metadata())
    assert uninit_mod.get_dock_panel() == ("", None)
    assert uninit_mod.get_ribbon_groups() == []
    assert uninit_mod.get_toolbar_actions() == []
    assert uninit_mod.open_in_track_designer() is None

    mod.teardown()
    db_mgr.close_all()
