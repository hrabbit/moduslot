"""Tests for Track Designer hand-off, module registration, and preferences widget."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.module import SketcherModule
from modules.sketcher.preferences_widget import SketcherPreferencesWidget
from modules.sketcher.solver import STRATEGY_CONTINUOUS
from modules.sketcher.view import SketcherView
from moduslot.core.config import ConfigManager
from moduslot.modules.base import ModuleMetadata
from moduslot.services.event_bus import EventBus


def _make_oval() -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(16):
        pts.append((-350.0 + 700.0 * (i / 16.0), -292.0))
    for i in range(20):
        ang = -math.pi / 2.0 + math.pi * (i / 20.0)
        pts.append((350.0 + 292.0 * math.cos(ang), 292.0 * math.sin(ang)))
    for i in range(16):
        pts.append((350.0 - 700.0 * (i / 16.0), 292.0))
    for i in range(20):
        ang = math.pi / 2.0 + math.pi * (i / 20.0)
        pts.append((-350.0 + 292.0 * math.cos(ang), 292.0 * math.sin(ang)))
    return pts


def test_export_to_track_designer_bundles_track_and_space_and_emits_switch(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Export to Track Designer serializes pieces + Space and emits module_switch_requested."""
    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    pm = PartsManagerEngine()
    pm.reload_catalog()
    bus = EventBus()

    space_file = tmp_path / "basement_table.json"
    space_file.write_text(
        json.dumps(
            {
                "name": "Basement Table",
                "outer_polygons": [[[0.0, 0.0], [2400.0, 0.0], [2400.0, 1200.0], [0.0, 1200.0]]],
            }
        ),
        encoding="utf-8",
    )

    engine = SketcherEngine(parts_engine=pm)
    view = SketcherView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)

    # Attempting export before generation emits warning and returns None
    assert view.export_to_track_designer() is None

    assert view.select_space_file(space_file) is True
    view.canvas.set_stroke(_make_oval(), closed=True)
    res = view.generate_track_sync()
    assert res is not None and res.success is True

    emitted: list[tuple[str, dict[str, Any]]] = []
    bus.module_switch_requested.connect(lambda mid, payload: emitted.append((mid, payload)))

    payload = view.export_to_track_designer()
    assert payload is not None
    assert len(emitted) == 1
    target_mod, received = emitted[0]
    assert target_mod == "track_designer"
    assert received["space_id"] == "basement_table"
    assert received["space_underlay_path"] == str(space_file)
    assert len(received["pieces"]) == len(res.pieces)
    assert len(received["bom"]) == len(res.bom)
    assert Path(received["track_path"]).is_file()


def test_sketcher_module_lifecycle_and_preferences_widget(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """SketcherModule builds toolbar, menus, dock, dashboard card, and preferences cleanly."""
    from moduslot.services.db import DatabaseManager

    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    cfg = ConfigManager(config_path=tmp_path / "config.json")
    cfg.load_config()
    bus = EventBus()
    db_mgr = DatabaseManager()

    prefs = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(prefs)
    prefs.grid_visible_checkbox.setChecked(False)
    prefs.grid_spacing_spin.setValue(50)
    prefs.loop_snap_spin.setValue(25)
    prefs.smoothing_spin.setValue(2.5)
    prefs.strategy_combo.setCurrentIndex(1)
    prefs.max_gap_spin.setValue(12.0)
    saved = prefs.save_settings()
    assert saved["default_strategy"] == STRATEGY_CONTINUOUS
    assert saved["grid_spacing_mm"] == 50

    reloaded = SketcherPreferencesWidget(config_manager=cfg, event_bus=bus)
    qtbot.addWidget(reloaded)
    assert reloaded.grid_visible_checkbox.isChecked() is False
    assert reloaded.grid_spacing_spin.value() == 50
    assert reloaded.loop_snap_spin.value() == 25

    meta = ModuleMetadata(
        id="sketcher",
        name="Sketcher",
        version="1.0.0",
        description="Sketcher",
        author="ModuSlot Team",
        icon="edit-3",
        entry_point="modules.sketcher.module:SketcherModule",
        dependencies=["parts_manager", "spaces"],
    )
    mod = SketcherModule(meta)
    pm = PartsManagerEngine()
    pm.reload_catalog()
    mod.initialize(event_bus=bus, db_manager=db_mgr, parts_engine=pm)
    actions_first = mod.get_toolbar_actions()
    assert len(actions_first) >= 10
    assert mod.get_toolbar_actions() == actions_first  # cached path
    menus = mod.get_menu_actions()
    assert "File" in menus
    assert mod.get_dock_widget() is None
    dock_title, dock_panel = mod.get_dock_panel()
    assert dock_title == "Track Generator"
    assert dock_panel is not None
    assert mod.get_dashboard_widget() is not None
    assert mod.get_preferences_widget(config_manager=cfg) is not None
    assert mod.get_default_config()["grid_spacing_mm"] == 100
    assert mod.get_document_name() is None
    assert mod.is_dirty() is False

    # Exercise view async generation, brand/system/space selectors, opacity slider & recent menu
    view = mod.get_view()
    assert isinstance(view, SketcherView)
    qtbot.addWidget(view)
    view.toolbar.brand_combo.setCurrentIndex(0)
    view.toolbar.system_combo.setCurrentIndex(0)
    view.properties_dock.opacity_slider.setValue(70)
    assert view.canvas.track_item.opacity() == 0.7

    space_file = tmp_path / "async_table.json"
    space_file.write_text(
        json.dumps(
            {
                "name": "Async Table",
                "boundary_polygon": [
                    {"x": 0.0, "y": 0.0},
                    {"x": 2400.0, "y": 0.0},
                    {"x": 2400.0, "y": 1200.0},
                    {"x": 0.0, "y": 1200.0},
                ],
            }
        ),
        encoding="utf-8",
    )
    assert view.select_space_file(space_file) is True
    view.canvas.set_stroke(_make_oval(), closed=True)
    assert view.generate_track_async() is True
    qtbot.waitUntil(lambda: len(view.canvas.track_item.pieces) > 0, timeout=5000)
    assert view.wait_for_worker(5000) is True

    # Save sketch so _rebuild_recent_menu populates entries
    saved_path = view.save_sketch_to_path(tmp_path / "recent_demo.mssketch")
    assert mod.get_document_name() == saved_path.name
    mod._rebuild_recent_menu()
    assert mod._recent_menu is not None
    assert len(mod._recent_menu.actions()) >= 3

    # Trigger EventBus updates
    bus.preferences_updated.emit({})
    bus.space_saved.emit(str(space_file))
    mod.teardown()
