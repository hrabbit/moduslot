"""Tests for Sketcher generated track_mode & flow_direction metadata and Track Designer hand-off."""

from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.solver.base import FittedPiece, resolve_generated_track_mode
from modules.sketcher.storage import SketchDocument, load_sketch_document, save_sketch_document
from modules.sketcher.view import SketcherView
from modules.track_designer.module import TrackDesignerModule
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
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


def test_resolve_generated_track_mode_analog_and_digital() -> None:
    """Dual-mode/analog systems default to 'analog'; digital-only resolve 'digital'."""
    dual_pm = SimpleNamespace(
        list_systems=lambda: [
            {"system_id": "scalextric_sport_132", "system_types": ["analogue", "digital"]}
        ],
        get_part=lambda _pn: {"system_types": ["analogue", "digital"]},
    )
    assert resolve_generated_track_mode("scalextric_sport_132", (), dual_pm) == "analog"

    digital_sys_pm = SimpleNamespace(
        list_systems=lambda: [{"system_id": "digital_only_sys", "system_types": ["digital"]}],
        get_part=lambda _pn: None,
    )
    assert resolve_generated_track_mode("digital_only_sys", (), digital_sys_pm) == "digital"

    digital_piece = FittedPiece(
        instance_id="p1",
        part_number="C7036",
        name="Double Lane Changer",
        system_id="scalextric_sport_132",
        brand_id="scalextric",
        position=(0.0, 0.0),
        rotation_deg=0.0,
        is_flipped=False,
        length_mm=525.0,
        entry_port_id="port_entry",
        exit_port_id="port_exit",
        part_def={"system_types": ["digital"]},
    )
    assert (
        resolve_generated_track_mode("scalextric_sport_132", [digital_piece], dual_pm) == "digital"
    )


def test_mssketch_generated_track_metadata_roundtrip_and_legacy_fallback(tmp_path: Path) -> None:
    """`.mssketch` preserves track metadata and defaults legacy files to analog/forward."""
    doc = SketchDocument(
        space_id="demo",
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        stroke_points=[(0.0, 0.0), (100.0, 0.0)],
        is_closed=True,
        generated_track={
            "schema_version": "1.0",
            "metadata": {"track_mode": "digital", "flow_direction": "reverse"},
            "pieces": [],
        },
    )
    saved = save_sketch_document(doc, tmp_path / "with_meta.mssketch")
    reloaded = load_sketch_document(saved)
    assert reloaded is not None
    assert reloaded.generated_track is not None
    assert reloaded.generated_track["metadata"]["track_mode"] == "digital"
    assert reloaded.generated_track["metadata"]["flow_direction"] == "reverse"

    # Legacy .mssketch with generated_track lacking metadata defaults cleanly
    legacy_path = tmp_path / "legacy.mssketch"
    legacy_path.write_text(
        json.dumps(
            {
                "format_version": "1.0",
                "space_id": "legacy_space",
                "brand_id": "scalextric",
                "system_id": "scalextric_sport_132",
                "stroke_points": [[0.0, 0.0], [100.0, 0.0]],
                "is_closed": True,
                "generated_track": {"schema_version": "1.0", "pieces": []},
            }
        ),
        encoding="utf-8",
    )
    legacy = load_sketch_document(legacy_path)
    assert legacy is not None
    assert legacy.generated_track is not None
    assert legacy.generated_track["metadata"]["track_mode"] == "analog"
    assert legacy.generated_track["metadata"]["flow_direction"] == "forward"


def test_export_to_track_designer_handoff_applies_mode_and_flow_direction(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Sketcher export includes track_mode/flow_direction and TrackDesigner applies them."""
    monkeypatch.setenv("MODUSLOT_HOME", str(tmp_path / ".moduslot"))
    pm = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    pm.reload_catalog()
    bus = EventBus()
    db_mgr = DatabaseManager()

    space_file = tmp_path / "table.json"
    space_file.write_text(
        json.dumps(
            {
                "name": "Test Table",
                "outer_polygons": [[[0.0, 0.0], [2400.0, 0.0], [2400.0, 1200.0], [0.0, 1200.0]]],
            }
        ),
        encoding="utf-8",
    )

    sketch_engine = SketcherEngine(parts_engine=pm)
    sketch_view = SketcherView(engine=sketch_engine, event_bus=bus)
    qtbot.addWidget(sketch_view)

    assert sketch_view.select_space_file(space_file) is True
    sketch_view.canvas.set_stroke(_make_oval(), closed=True)
    res = sketch_view.generate_track_sync()
    assert res is not None and res.success is True
    assert res.track_set is not None
    assert res.track_set["metadata"] == {"track_mode": "analog", "flow_direction": "forward"}

    payload = sketch_view.export_to_track_designer()
    assert payload is not None
    assert payload["track_mode"] == "analog"
    assert payload["flow_direction"] == "forward"
    assert payload["metadata"] == {"track_mode": "analog", "flow_direction": "forward"}
    assert payload["track_set"]["metadata"] == {"track_mode": "analog", "flow_direction": "forward"}

    # Hand off to TrackDesignerModule and verify mode/flow metadata & solvers initialize cleanly
    td_meta = ModuleMetadata(
        id="track_designer",
        name="Track Designer",
        version="1.0.0",
        description="Track Designer",
        author="ModuSlot Team",
        icon="route",
        entry_point="modules.track_designer.module:TrackDesignerModule",
        dependencies=["parts_manager"],
    )
    td_mod = TrackDesignerModule(td_meta)
    td_mod.initialize(event_bus=bus, db_manager=db_mgr)
    td_engine = td_mod.get_engine()
    assert td_engine is not None
    td_engine.set_parts_engine(pm)
    td_view = td_mod.get_view()
    assert td_view is not None
    qtbot.addWidget(td_view)

    assert td_mod.receive_handoff(payload) is True
    assert td_engine.track_mode == "analog"
    assert td_engine.flow_direction == "forward"
    assert len(td_engine.graph.pieces) == len(res.pieces)

    # Also verify explicit digital/reverse metadata hand-off is honored
    custom_payload = dict(payload)
    custom_payload["track_mode"] = "digital"
    custom_payload["flow_direction"] = "reverse"
    assert td_mod.receive_handoff(custom_payload) is True
    assert td_engine.track_mode == "digital"
    assert td_engine.flow_direction == "reverse"

    td_mod.teardown()
    db_mgr.close_all()
