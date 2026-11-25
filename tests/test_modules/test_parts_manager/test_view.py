"""UI tests for PartsManagerView (catalog tree, selection, 2D/3D/Split canvases, ribbon)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import (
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

    groups = view.get_ribbon_groups()
    assert [g["title"] for g in groups] == ["View Mode", "Catalog Actions"]
    assert len(view.get_ribbon_actions()) == 6

    # Default is split view
    assert view.view_mode == VIEW_MODE_SPLIT
    assert not view.canvas_2d.isHidden()
    assert not view.canvas_3d.isHidden()

    # Switch to 2D via button click
    qtbot.mouseClick(view.btn_mode_2d, Qt.MouseButton.LeftButton)
    assert view.view_mode == VIEW_MODE_2D
    assert not view.canvas_2d.isHidden()
    assert view.canvas_3d.isHidden()

    # Switch to 3D via button click
    qtbot.mouseClick(view.btn_mode_3d, Qt.MouseButton.LeftButton)
    assert view.view_mode == VIEW_MODE_3D
    assert view.canvas_2d.isHidden()
    assert not view.canvas_3d.isHidden()

    # Switch back to Split via ribbon action
    view.action_view_split.trigger()
    assert view.view_mode == VIEW_MODE_SPLIT
    assert not view.canvas_2d.isHidden()
    assert not view.canvas_3d.isHidden()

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
