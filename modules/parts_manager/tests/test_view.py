"""UI tests for PartsManagerView (catalog tree, selection, 2D/3D/Split canvases, ribbon)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QToolButton
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import (
    LAYER1_TABLE_HEADERS,
    PASSIVE_LAYER4_TEXT,
    VIEW_MODE_2D,
    VIEW_MODE_3D,
    VIEW_MODE_SPLIT,
    PartsManagerView,
)
from slotforge.services.event_bus import EventBus


def test_view_tree_population_filtering_and_selection(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Catalog tree populates Brand -> Scale -> Category -> Part and drives blueprint + dock."""
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    engine = PartsManagerEngine()
    engine.reload_catalog()

    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    engine.part_selected.connect(view.display_part)

    view.refresh_catalog_tree()
    assert view.catalog_tree.topLevelItemCount() >= 2
    assert "parts" in view.catalog_count_label.text()

    # Filter specifically to Carrera 20577
    view.search_input.setText("20577")
    assert view.catalog_count_label.text() == "1 parts"

    # Locate the leaf item and select it
    brand_item = view.catalog_tree.topLevelItem(0)
    assert brand_item is not None
    scale_item = brand_item.child(0)
    assert scale_item is not None
    cat_item = scale_item.child(0)
    assert cat_item is not None
    leaf_item = cat_item.child(0)
    assert leaf_item is not None

    view.catalog_tree.setCurrentItem(leaf_item)
    assert view.canvas_2d.part is not None
    assert view.canvas_2d.part["part_number"] == "20577"
    assert view.canvas_3d.part is not None
    assert view.dock.current_part is not None

    # Render both canvases cleanly (exercises paintEvent with real geometry)
    view.resize(1000, 640)
    view.show()
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()

    # Also test rendering an active Layer 4 part (Carrera 30347), invalid boundary, and empty state
    part_30347 = engine.get_part("30347")
    view.display_part(part_30347)
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()

    view.display_part({"id": "invalid_poly", "surface": {"boundary_polygon": []}})
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()

    view.display_part(None)
    assert not view.canvas_2d.grab().isNull()
    assert not view.canvas_3d.grab().isNull()


def test_view_mode_switching_and_ribbon_actions(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """View toggle buttons and ribbon actions switch cleanly between 2D, 3D, and Split modes."""
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    engine = PartsManagerEngine()
    engine.reload_catalog()
    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)
    view.show()

    # No duplicate in-canvas view mode buttons exist above the schematics
    assert not hasattr(view, "btn_mode_2d")
    assert not hasattr(view, "btn_mode_3d")
    assert not hasattr(view, "btn_mode_split")
    assert view.schematics_section.findChildren(QPushButton) == []
    assert view.schematics_section.findChildren(QToolButton) == []

    groups = view.get_ribbon_groups()
    assert [g["title"] for g in groups] == ["View Mode", "Catalog Actions"]
    assert len(view.get_ribbon_actions()) == 6

    mode_events: list[str] = []
    view.view_mode_changed.connect(mode_events.append)

    # Default is split view
    assert view.view_mode == VIEW_MODE_SPLIT
    assert not view.canvas_2d.isHidden()
    assert not view.canvas_3d.isHidden()

    # Switch to 2D via ribbon action
    view.action_view_2d.trigger()
    assert view.view_mode == VIEW_MODE_2D
    assert not view.canvas_2d.isHidden()
    assert view.canvas_3d.isHidden()
    assert mode_events[-1] == VIEW_MODE_2D

    # Switch to 3D via ribbon action
    view.action_view_3d.trigger()
    assert view.view_mode == VIEW_MODE_3D
    assert view.canvas_2d.isHidden()
    assert not view.canvas_3d.isHidden()
    assert mode_events[-1] == VIEW_MODE_3D

    # Switch back to Split via ribbon action
    view.action_view_split.trigger()
    assert view.view_mode == VIEW_MODE_SPLIT
    assert not view.canvas_2d.isHidden()
    assert not view.canvas_3d.isHidden()
    assert mode_events[-1] == VIEW_MODE_SPLIT

    with pytest.raises(ValueError, match="Unsupported view mode"):
        view.set_view_mode("wireframe")

    # Validate when nothing is selected -> warning toast
    assert view.validate_selected_part() == ["No part selected."]
    assert toasts[-1][2] == "warning"

    # Validate valid part -> success toast
    view.display_part(engine.get_part("20577"))
    assert view.validate_selected_part() == []
    assert toasts[-1][2] == "success"

    # Validate broken part -> error toast
    view.display_part({"id": "broken_part"})
    assert view.validate_selected_part()
    assert toasts[-1][2] == "error"

    # Open user folder invokes QDesktopServices.openUrl
    with patch("modules.parts_manager.view.QDesktopServices.openUrl", return_value=True) as mock_op:
        opened_path = view.open_user_parts_folder()
        assert Path(opened_path).is_dir()
        mock_op.assert_called_once()


def test_view_central_scroll_area_layers_and_anchor_scrolling(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Layers 1–4 reside in central_scroll_area, populate accurately, and support anchor jumps."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()
    part_20577 = engine.get_part("20577")
    part_30347 = engine.get_part("30347")
    assert part_20577 is not None and part_30347 is not None

    view = PartsManagerView(engine=engine)
    qtbot.addWidget(view)
    view.resize(1100, 500)
    view.show()

    # Layers 1–4 sections are children of the central scroll area content
    assert view.central_scroll_area.widget() is view.central_scroll_content
    for section in (
        view.schematics_section,
        view.layer1_section,
        view.layer2_section,
        view.layer3_section,
        view.layer4_section,
    ):
        assert view.central_scroll_content.isAncestorOf(section)

    # Verify Layer 1 horizontal 7-column headers (Friction precedes Material / Texture)
    assert view.layer1_table.columnCount() == 7
    actual_headers = [
        view.layer1_table.horizontalHeaderItem(c).text()
        for c in range(view.layer1_table.columnCount())
    ]
    assert actual_headers == LAYER1_TABLE_HEADERS
    assert actual_headers == [
        "Width",
        "Length",
        "Thickness",
        "Sweep Angle",
        "Boundary Vertices",
        "Friction (μ)",
        "Material / Texture",
    ]
    assert "Friction" in actual_headers[5]
    assert "Material" in actual_headers[6]
    assert view.layer1_table.horizontalHeader().stretchLastSection() is True
    assert view.layer1_table.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

    # Populate Carrera 20509 (Standard Straight 345mm) -> length=345.0 mm, sweep=—
    part_20509 = engine.get_part("20509")
    assert part_20509 is not None
    view.display_part(part_20509)
    assert view.layer1_table.rowCount() == 1
    straight_row = [view.layer1_table.item(0, c).text() for c in range(7)]
    assert straight_row == [
        "198.0 mm",
        "345.0 mm",
        "8.0 mm",
        "—",
        "4 vertices",
        "0.86",
        "ABS-Polymer / textured_asphalt",
    ]
    single_row_height = view.layer1_table.height()

    # Populate Carrera 20577 (Curve 1/30°, passive Layer 4) -> length=—, sweep=30.0°
    view.display_part(part_20577)
    assert view.layer1_table.rowCount() == 1
    curve_row = [view.layer1_table.item(0, c).text() for c in range(7)]
    assert curve_row[0] == "198.0 mm"
    assert curve_row[1] == "—"
    assert curve_row[2] == "8.0 mm"
    assert curve_row[3] == "30.0°"
    assert curve_row[4] == "66 vertices"
    assert curve_row[5] == "0.86"
    assert "ABS-Polymer" in curve_row[6]

    # Compound / variant geometry stacks additional rows under the same 7 headers
    compound_part = {
        "id": "compound_test",
        "surfaces": [
            part_20509["surface"],
            part_20577["surface"],
        ],
    }
    view.display_part(compound_part)
    assert view.layer1_table.rowCount() == 2
    assert view.layer1_table.item(0, 1).text() == "345.0 mm"
    assert view.layer1_table.item(0, 3).text() == "—"
    assert view.layer1_table.item(1, 1).text() == "—"
    assert view.layer1_table.item(1, 3).text() == "30.0°"
    assert view.layer1_table.height() > single_row_height

    # Sub-section geometry inside primary surface also stacks cleanly
    sub_section_part = {
        "id": "subsection_test",
        "surface": {
            **part_20509["surface"],
            "sub_sections": [part_20577["surface"]],
        },
    }
    view.display_part(sub_section_part)
    assert view.layer1_table.rowCount() == 2

    # Restore Carrera 20577 to assert Layers 2–4
    view.display_part(part_20577)

    assert view.layer2_table.rowCount() == 2
    assert view.layer2_table.item(0, 0).text() == "PORT_A"
    assert view.layer2_table.item(0, 1).text() == "(299.00, 0.00)"
    assert view.layer2_table.item(0, 2).text() == "(0.000, -1.000)"
    assert view.layer2_table.item(0, 3).text() == "198.0 mm"
    assert "PORT_A_L0" in view.layer2_table.item(0, 6).text()
    assert view.layer2_table.item(1, 0).text() == "PORT_B"

    assert view.layer3_table.rowCount() == 2
    assert view.layer3_table.item(0, 0).text() == "SLOT_INNER"
    assert view.layer3_table.item(0, 1).text() == "arc"
    assert view.layer3_table.item(0, 2).text() == "PORT_A_L0 → PORT_B_L0"
    assert view.layer3_table.item(0, 3).text() == "130.90 mm"
    assert view.layer3_table.item(0, 4).text() == "3.0 × 8.0 mm"
    assert view.layer3_table.item(0, 5).text() == "12.0 mm"
    assert view.layer3_table.item(0, 6).text() == "Yes"
    assert view.layer3_table.item(1, 3).text() == "182.74 mm"

    assert view.layer4_passive_badge.text() == PASSIVE_LAYER4_TEXT
    assert not view.layer4_passive_badge.isHidden()
    assert view.layer4_table.isHidden()

    # Populate Carrera 30347 (active Layer 4)
    view.display_part(part_30347)
    assert view.layer4_passive_badge.isHidden()
    assert not view.layer4_table.isHidden()
    assert view.layer4_table.rowCount() == 4
    elem_types = [view.layer4_table.item(r, 0).text() for r in range(view.layer4_table.rowCount())]
    assert elem_types.count("Sensor") == 2
    assert elem_types.count("Switch") == 2

    # Programmatic scroll methods adjust vertical scrollbar without error
    vbar = view.central_scroll_area.verticalScrollBar()
    assert vbar.maximum() > 0

    view.scroll_to_layer(1)
    y_l1 = vbar.value()
    assert y_l1 > 0

    view.scroll_to_layer(3)
    y_l3 = vbar.value()
    assert y_l3 >= y_l1

    view.scroll_to_layer(4)
    y_l4 = vbar.value()
    assert y_l4 >= y_l3

    view.scroll_to_schematics()
    assert vbar.value() == 0

    # Dock anchor buttons are wired directly to view scroll methods
    view.dock.btn_nav_layer2.click()
    assert vbar.value() > 0
    view.dock.btn_nav_schematics.click()
    assert vbar.value() == 0

    with pytest.raises(ValueError, match="Unsupported specification layer"):
        view.scroll_to_layer(5)

    # Clearing resets tables and restores passive badge
    view.display_part(None)
    assert view.layer1_table.rowCount() == 0
    assert view.layer2_table.rowCount() == 0
    assert view.layer3_table.rowCount() == 0
    assert view.layer4_table.rowCount() == 0
    assert not view.layer4_passive_badge.isHidden()
