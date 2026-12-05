"""Verification tests for canonical AFX-70604 / 8625 9\" Squeeze Track."""

from __future__ import annotations

from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.validator import validate_track_part
from modules.parts_manager.view import PartsManagerView
from moduslot.services.event_bus import EventBus


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    user_dir = tmp_path / "user_parts"
    user_dir.mkdir(parents=True, exist_ok=True)
    engine = PartsManagerEngine(user_parts_dir=user_dir)
    engine.reload_catalog()
    return engine


def test_afx_70604_canonical_sku_and_alias_consolidation(tmp_path: Path) -> None:
    """Searching for '70604', '8625', or 'AFX-8625' resolves to AFX-70604 with no duplicates."""
    engine = _make_engine(tmp_path)

    for query in ("70604", "8625", "AFX-8625"):
        results = engine.get_catalog({"search": query})
        pns = [p["part_number"] for p in results]
        assert "AFX-70604" in pns, f"Query {query!r} did not return AFX-70604"
        assert "AFX-8625" not in pns

    for key in ("AFX-70604", "70604", "8625", "AFX-8625"):
        part = engine.get_part(key)
        assert part is not None
        assert part["part_number"] == "AFX-70604"

    # Exactly one 9" Squeeze Track entry exists in the Tomy AFX catalog
    afx_parts = engine.get_catalog({"brand": "Tomy AFX"})
    squeeze_parts = [p for p in afx_parts if "squeeze" in str(p.get("name", "")).lower()]
    assert len(squeeze_parts) == 1
    assert squeeze_parts[0]["part_number"] == "AFX-70604"


def test_afx_70604_dimensions_and_squeeze_pitch(tmp_path: Path) -> None:
    """9.0\" x 3.0\" roadbed narrowing from 38.10 mm pitch at ports to 19.05 mm at midpoint."""
    engine = _make_engine(tmp_path)
    part = engine.get_part("AFX-70604")
    assert part is not None
    assert validate_track_part(part, allow_legacy=False) == []

    surface = part["surface"]
    assert surface["length_mm"] == pytest.approx(228.6, abs=1e-6)
    assert surface["width_mm"] == pytest.approx(76.2, abs=1e-6)

    ports = {p["port_id"]: p for p in part["ports"]}
    assert ports["PORT_A"]["position"] == {"x": 0.0, "y": 0.0}
    assert ports["PORT_B"]["position"] == {"x": 0.0, "y": 228.6}

    # Port A and Port B terminal pitch = 38.10 mm (1.5")
    for port_id in ("PORT_A", "PORT_B"):
        xs = sorted(t["position"]["x"] for t in ports[port_id]["terminals"])
        assert xs[1] - xs[0] == pytest.approx(38.10, abs=1e-6)

    # Midpoint (y = 114.3) lane pitch = 19.05 mm (0.75")
    slots = {s["slot_id"]: s for s in part["slots"]}
    l0_mid = slots["SLOT_L0"]["geometry"]["segments"][0]["p3"]
    l1_mid = slots["SLOT_L1"]["geometry"]["segments"][0]["p3"]
    assert l0_mid["y"] == pytest.approx(114.3, abs=1e-6)
    assert l1_mid["y"] == pytest.approx(114.3, abs=1e-6)
    assert l1_mid["x"] - l0_mid["x"] == pytest.approx(19.05, abs=1e-6)


def test_afx_70604_renders_cleanly_in_2d_and_3d(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """AFX-70604 renders cleanly in PartsManagerView 2D and 3D canvases."""
    assert isolated_runtime_root.name == ".moduslot"
    bus = EventBus()
    engine = PartsManagerEngine()
    engine.reload_catalog()

    part = engine.get_part("AFX-70604")
    assert part is not None
    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    view.display_part(part)
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()
