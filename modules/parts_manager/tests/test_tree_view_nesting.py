"""UI tests verifying v2.5 catalog QTreeWidget brand/system/set nesting and dock alignment."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import PartsManagerView


def test_catalog_tree_contains_exact_registered_brands_and_nests_carrera_go(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Top-level tree nodes match registered brands exactly; Carrera GO!!! nests under Carrera."""
    assert isolated_runtime_root.name == ".moduslot"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    dock = PartsSpecificationsDock()
    qtbot.addWidget(dock)
    view = PartsManagerView(engine=engine, dock=dock)
    qtbot.addWidget(view)
    engine.part_selected.connect(view.display_part)
    view.refresh_catalog_tree()

    # Top-level items must match the registered Tier 1 brands exactly (Carrera, Scalextric)
    registered_brand_names = sorted(b["name"] for b in engine.get_brands())
    top_level_names = [
        view.catalog_tree.topLevelItem(i).text(0)
        for i in range(view.catalog_tree.topLevelItemCount())
    ]
    assert top_level_names == registered_brand_names
    assert top_level_names == ["Carrera", "Scalextric", "Tomy AFX"]
    assert "Carrera GO!!!" not in top_level_names

    # Verify Carrera root node styling and child Tier 2 systems
    carrera_item = view.catalog_tree.topLevelItem(0)
    assert carrera_item is not None
    assert carrera_item.text(0) == "Carrera"
    assert carrera_item.data(0, Qt.ItemDataRole.UserRole + 1) == "#E2001A"

    carrera_system_names = [carrera_item.child(i).text(0) for i in range(carrera_item.childCount())]
    assert "Carrera Digital 124/132 Standard Track" in carrera_system_names
    assert "Carrera GO!!!" in carrera_system_names

    # Verify Scalextric root node styling and child Tier 2 system
    scalextric_item = view.catalog_tree.topLevelItem(1)
    assert scalextric_item is not None
    assert scalextric_item.text(0) == "Scalextric"
    assert scalextric_item.data(0, Qt.ItemDataRole.UserRole + 1) == "#005CAB"
    scalextric_systems = [
        scalextric_item.child(i).text(0) for i in range(scalextric_item.childCount())
    ]
    assert scalextric_systems == ["Scalextric Sport 1:32 Track"]

    # Locate Carrera GO!!! system node and verify it contains Categories and Tier 5 Boxed Set
    go_system_item = next(
        carrera_item.child(i)
        for i in range(carrera_item.childCount())
        if carrera_item.child(i).text(0) == "Carrera GO!!!"
    )
    go_children_texts = [
        go_system_item.child(i).text(0) for i in range(go_system_item.childCount())
    ]
    assert "Straight" in go_children_texts
    assert "Curve" in go_children_texts
    set_items = [
        go_system_item.child(i)
        for i in range(go_system_item.childCount())
        if go_system_item.child(i).text(0).startswith("Set: ")
    ]
    assert len(set_items) >= 1

    # Selecting a Carrera GO part updates dock to display Brand: Carrera and System: Carrera GO!!!
    part_61602 = engine.get_part("61602")
    assert part_61602 is not None
    view.display_part(part_61602)
    assert "Brand: Carrera" in dock.metadata_label.text()
    assert dock.system_standard_label.text() == "System: Carrera GO!!!"

    # Selecting a Carrera GO boxed set node in the tree updates the dock cleanly
    view.catalog_tree.setCurrentItem(set_items[0])
    assert "Brand: Carrera" in dock.metadata_label.text()
    assert dock.system_standard_label.text() == "System: Carrera GO!!!"
