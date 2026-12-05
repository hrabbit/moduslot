"""Integration and UI tests for ``InventoryModule``, ``InventoryView``, and ``module.json``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QTableView
from pytestqt.qtbot import QtBot

from modules.inventory.engine import InventoryEngine
from modules.inventory.module import InventoryModule, InventorySummaryCard
from modules.inventory.table import COL_LOCATION, COL_NOTES, PartThumbnailWidget
from modules.inventory.view import InventoryView
from moduslot.core import paths
from moduslot.modules.base import ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus

_MODULE_JSON = Path(__file__).resolve().parents[1] / "module.json"


class _MockPartsEngine:
    """In-memory parts_manager engine with sample Layer 1/3 geometry for UI rendering."""

    def get_brands(self) -> list[dict[str, Any]]:
        return [
            {"brand_id": "scalextric", "name": "Scalextric"},
            {"brand_id": "carrera", "name": "Carrera"},
        ]

    def get_systems(self) -> list[dict[str, Any]]:
        return [
            {
                "system_id": "scalextric_sport_132",
                "brand_id": "scalextric",
                "name": "Scalextric Sport",
            }
        ]

    def get_catalog(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "c8205",
                "part_number": "C8205",
                "brand_id": "scalextric",
                "brand": "Scalextric",
                "system_id": "scalextric_sport_132",
                "scales": ["1:32"],
                "name": "Standard Straight 350mm",
                "category": "Straight",
                "surface": {
                    "boundary_polygon": [
                        [0.0, 0.0],
                        [350.0, 0.0],
                        [350.0, 156.0],
                        [0.0, 156.0],
                    ]
                },
                "slots": [
                    {
                        "id": "L0",
                        "geometry": {
                            "type": "line",
                            "start": [0.0, 39.0],
                            "end": [350.0, 39.0],
                        },
                    }
                ],
            },
            {
                "id": "c8206",
                "part_number": "C8206",
                "brand_id": "scalextric",
                "brand": "Scalextric",
                "system_id": "scalextric_sport_132",
                "scales": ["1:32"],
                "name": "R2 Curve 45°",
                "category": "Curve",
            },
        ]


class _MockPartsModule:
    def __init__(self, engine: _MockPartsEngine) -> None:
        self._engine = engine

    def get_engine(self) -> _MockPartsEngine:
        return self._engine


class _MockModuleManager:
    def __init__(self, parts_mod: _MockPartsModule) -> None:
        self._parts_mod = parts_mod

    def get_module(self, module_id: str) -> Any:
        if module_id == "parts_manager":
            return self._parts_mod
        return None


def test_module_manifest_strict_dependency_audit() -> None:
    """module.json declares strictly {'parts_manager': '^1.0.0'} with no other module deps."""
    manifest = json.loads(_MODULE_JSON.read_text(encoding="utf-8"))
    assert manifest["id"] == "inventory"
    assert manifest["entry_point"] == "modules.inventory.module:InventoryModule"
    assert manifest["dependencies"] == {"parts_manager": "^1.0.0"}
    assert manifest["python_dependencies"] == []
    assert manifest["icon"] == "package"


def test_module_initialization_ribbon_and_view_interactions(
    qtbot: QtBot,
    tmp_path: Path,
) -> None:
    """InventoryModule builds view, updates stock live, emits inspect signal, and tears down."""
    paths.set_runtime_root(tmp_path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    try:
        manifest = json.loads(_MODULE_JSON.read_text(encoding="utf-8"))
        meta = ModuleMetadata(
            id=manifest["id"],
            name=manifest["name"],
            version=manifest["version"],
            description=manifest["description"],
            author=manifest["author"],
            icon=manifest["icon"],
            entry_point=manifest["entry_point"],
            dependencies=manifest["dependencies"],
            python_dependencies=manifest["python_dependencies"],
        )
        module = InventoryModule(meta)
        module.set_module_manager(_MockModuleManager(_MockPartsModule(_MockPartsEngine())))
        module.initialize(event_bus=bus, db_manager=db_mgr)

        view = module.get_view()
        engine = module.get_engine()
        assert isinstance(view, InventoryView)
        assert isinstance(engine, InventoryEngine)
        assert isinstance(view.table, QTableView)
        qtbot.addWidget(view)

        # Ribbon groups & menu actions
        groups = module.get_ribbon_groups()
        assert len(groups) == 1
        assert groups[0]["title"] == "Inventory"
        actions = groups[0]["actions"]
        assert isinstance(actions, list)
        assert len(actions) == 3
        menus = module.get_menu_actions()
        assert "File" in menus and "Tools" in menus

        # Starts in "In My Inventory" mode -> empty initially
        assert view.in_stock_only is True
        assert view.table.rowCount() == 0
        assert view.empty_label.isHidden() is False

        # Switch to Full Catalog -> 2 catalog parts visible
        view.set_stock_mode(False)
        assert view.in_stock_only is False
        assert view.table.rowCount() == 2

        # Click [+2] and [+4] on C8205 -> quantity becomes 6, summary updates immediately
        qty_widget = view.table.get_quantity_widget("c8205")
        assert qty_widget is not None
        qty_widget.btn_inc2.click()
        assert view.lbl_total_pieces.text() == "2"
        assert view.lbl_unique_skus.text() == "1"
        assert view.lbl_top_brand.text() == "Scalextric"

        qty_widget.btn_inc4.click()
        assert view.lbl_total_pieces.text() == "6"

        # Click [-] -> 5, direct spinbox edit -> 8
        qty_widget.btn_dec.click()
        assert view.lbl_total_pieces.text() == "5"
        qty_widget.spinbox.setValue(8)
        assert view.lbl_total_pieces.text() == "8"

        # Inline location & notes edit persists to DB (locate row for c8205 dynamically)
        c8205_row = next(
            r
            for r in range(view.table.rowCount())
            if view.table.item(r, 1) is not None and view.table.item(r, 1).text() == "C8205"
        )
        loc_item = view.table.item(c8205_row, COL_LOCATION)
        notes_item = view.table.item(c8205_row, COL_NOTES)
        assert loc_item is not None and notes_item is not None
        loc_item.setText("Storage Box A")
        notes_item.setText("Primary straights")
        saved = engine.db.get_item("c8205")
        assert saved is not None
        assert saved["location"] == "Storage Box A"
        assert saved["notes"] == "Primary straights"

        # Switch back to "In My Inventory" -> only C8205 shown
        view.set_stock_mode(True)
        assert view.table.rowCount() == 1

        # View Blueprint emits EventBus.inspect_part_requested
        captured: list[tuple[str, str]] = []
        bus.inspect_part_requested.connect(lambda pn, sid: captured.append((pn, sid)))
        view.table.inspect_part_requested.emit("C8205", "scalextric_sport_132")
        assert captured == [("C8205", "scalextric_sport_132")]

        # Brand combo change updates system combo and filters
        scal_idx = view.brand_combo.findData("scalextric")
        assert scal_idx >= 0
        view.brand_combo.setCurrentIndex(scal_idx)
        assert view.table.rowCount() == 1

        # Dashboard widget reflects live counts and emits navigation on click
        card = module.get_dashboard_widget()
        assert isinstance(card, InventorySummaryCard)
        qtbot.addWidget(card)
        assert "8 pieces" in card.pieces_count_label.text()
        nav_targets: list[str] = []
        bus.active_module_changed.connect(nav_targets.append)
        card.open_button.click()
        assert nav_targets == ["inventory"]

        # Filter reset, on_activated, and catalog refresh
        view.search_input.setText("nonexistent")
        assert view.table.rowCount() == 0
        view.reset_filters()
        assert view.table.rowCount() == 1
        view.on_activated()
        assert view.refresh_catalog() == 2

        # Decrementing to 0 while in_stock_only removes row from table
        qty_in_stock = view.table.get_quantity_widget("c8205")
        assert qty_in_stock is not None
        qty_in_stock.spinbox.setValue(0)
        assert view.table.rowCount() == 0

        # Verify PartThumbnailWidget paints both populated and empty part definitions
        thumb = PartThumbnailWidget(_MockPartsEngine().get_catalog()[0])
        qtbot.addWidget(thumb)
        thumb.grab()

        empty_thumb = PartThumbnailWidget({})
        qtbot.addWidget(empty_thumb)
        empty_thumb.grab()

        module.teardown()
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)


def test_module_standalone_without_parts_manager(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """InventoryModule initializes gracefully without parts_manager and handles export dialog."""
    paths.set_runtime_root(tmp_path)
    bus = EventBus()
    db_mgr = DatabaseManager()
    try:
        meta = ModuleMetadata(
            id="inventory",
            name="Inventory Manager",
            version="1.0.0",
            dependencies=["parts_manager"],
        )
        module = InventoryModule(meta)
        module.initialize(event_bus=bus, db_manager=db_mgr)
        view = module.get_view()
        assert isinstance(view, InventoryView)
        qtbot.addWidget(view)
        assert view.table.rowCount() == 0

        # Exercise open_export_dialog with mocked exec() -> emits success toast
        toasts: list[tuple[str, str, str]] = []
        bus.toast_requested.connect(lambda lvl, title, msg: toasts.append((lvl, title, msg)))

        def _fake_exec(dlg: Any) -> int:
            dlg.perform_export()
            return int(dlg.DialogCode.Accepted)

        monkeypatch.setattr("modules.inventory.view.InventoryExportDialog.exec", _fake_exec)
        view.open_export_dialog()
        assert len(toasts) == 1
        assert toasts[0][0] == "success"

        module.teardown()
    finally:
        db_mgr.close_all()
        paths.set_runtime_root(None)
