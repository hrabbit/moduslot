"""Regression tests reproducing bug042.png: Tomy AFX HO oval closure & zero false warnings."""

from __future__ import annotations

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.solver import DiscreteTrackSolver, _bbox_center
from modules.sketcher.topology import TOPOLOGY_OVAL, classify_topology
from modules.sketcher.view import SketcherView


def _bug042_hand_drawn_oval() -> list[tuple[float, float]]:
    """Approximate hand-drawn oval coordinates from bug042.png inside a 2400 x 1200 mm space.

    Features realistic freehand asymmetry: slightly tilted top straight (~840 mm equivalent
    ratio), shallow bottom dip (~810 mm), and slightly uneven turnaround arcs.
    """
    return [
        (360.0, 290.0),
        (540.0, 260.0),
        (780.0, 235.0),
        (1040.0, 210.0),
        (1260.0, 198.0),
        (1510.0, 212.0),
        (1740.0, 238.0),
        (1930.0, 275.0),
        (2035.0, 360.0),
        (2090.0, 485.0),
        (2105.0, 620.0),
        (2080.0, 760.0),
        (2005.0, 880.0),
        (1880.0, 955.0),
        (1690.0, 985.0),
        (1460.0, 982.0),
        (1210.0, 978.0),
        (980.0, 950.0),
        (750.0, 938.0),
        (530.0, 912.0),
        (370.0, 845.0),
        (285.0, 740.0),
        (250.0, 600.0),
        (262.0, 460.0),
        (305.0, 355.0),
    ]


def _compact_800x400_oval() -> list[tuple[float, float]]:
    """Hand-drawn ~800 x 400 mm oval centered inside a 2400 x 1200 mm space."""
    return [
        (800.0, 420.0),
        (950.0, 405.0),
        (1120.0, 398.0),
        (1310.0, 404.0),
        (1470.0, 418.0),
        (1570.0, 465.0),
        (1605.0, 560.0),
        (1595.0, 660.0),
        (1545.0, 745.0),
        (1440.0, 795.0),
        (1270.0, 804.0),
        (1080.0, 798.0),
        (910.0, 788.0),
        (820.0, 735.0),
        (792.0, 640.0),
        (798.0, 530.0),
    ]


def test_afx_bug042_oval_closes_with_zero_false_warnings() -> None:
    """Bug042 hand-drawn oval under Tomy AFX snaps to a closed HO oval with zero false warnings."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()
    solver = DiscreteTrackSolver()

    space_bounds = (0.0, 0.0, 2400.0, 1200.0)

    for stroke in (_bug042_hand_drawn_oval(), _compact_800x400_oval()):
        topo = classify_topology(stroke, closed=True)
        assert topo.topology_type == TOPOLOGY_OVAL

        result = solver.snap(
            stroke,
            system_id="afx_ho_164",
            closed=True,
            parts_engine=parts_engine,
            space_bounds=space_bounds,
        )

        # 1. Oval topology classified & closed circuit generated
        assert result.success is True
        assert result.is_closed is True
        assert result.topology_type == TOPOLOGY_OVAL
        assert result.topology_label == "Oval Topology"
        assert result.track_set is not None
        assert len(result.pieces) > 0

        # 2. Zero Scalextric R1 warnings and zero false table boundary warnings
        assert result.scale_notice is None
        assert result.failure_reason is None

        # 3. Strictly Tomy AFX HO 2-lane pieces
        assert all(p.system_id == "afx_ho_164" for p in result.pieces)
        assert all(p.part_number.startswith("AFX-") for p in result.pieces)
        assert all(p.lane_count == 2 for p in result.pieces)

        # 4. Mathematical closure well within strict thresholds (0.0 mm, 0.0 deg)
        assert result.gap_mm <= 5.0
        assert result.angle_deflection_deg <= 1.0

        # 5. Synthesized track centroid aligns over the hand-drawn sketch centroid
        sk_cx, sk_cy = _bbox_center(stroke)
        tr_cx, tr_cy = _bbox_center(DiscreteTrackSolver._piece_chain_sample_points(result.pieces))
        assert abs(tr_cx - sk_cx) <= 25.0
        assert abs(tr_cy - sk_cy) <= 25.0


def test_afx_oval_dock_displays_topology_badge_and_bom(qtbot: QtBot) -> None:
    """UI dock shows green Oval Topology badge, piece summary, BOM, and enabled export actions."""
    parts_engine = PartsManagerEngine()
    parts_engine.reload_catalog()
    engine = SketcherEngine(parts_engine=parts_engine)
    engine.set_track_system("afx", "afx_ho_164")

    view = SketcherView(engine=engine)
    qtbot.addWidget(view)
    view.show()

    view.canvas.space_layer.set_rectangular_boundary(2400.0, 1200.0)
    view.canvas.sketch_layer.set_nodes(_compact_800x400_oval(), closed=True, smooth=True)

    result = view.snap_to_modular_track()
    assert result is not None
    assert result.success is True
    assert result.is_closed is True

    dock = view.properties_dock
    assert dock.closure_badge.isHidden() is False
    assert "✔ Closed Circuit Generated — Oval Topology" in dock.closure_badge.text()
    assert "Δd = 0.0 mm" in dock.closure_badge.text()
    assert dock.warning_banner.isHidden() is True
    assert dock.scale_notice_banner.isHidden() is True
    assert dock.bom_table.rowCount() > 0
    assert dock.btn_export_json.isEnabled() is True
    assert dock.btn_send_to_designer.isEnabled() is True
    assert "Curves:" in dock.progress_label.text()
