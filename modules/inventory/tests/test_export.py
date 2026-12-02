"""Unit and UI tests for ``InventoryExporter`` and ``InventoryExportDialog``."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from pytestqt.qtbot import QtBot

from modules.inventory.engine import InventoryEngine
from modules.inventory.export_dialog import (
    SCOPE_ALL,
    SCOPE_BRAND,
    SCOPE_BRAND_SCALE,
    InventoryExportDialog,
)
from modules.inventory.exporter import CSV_HEADERS, InventoryExporter
from moduslot.core import paths


def _sample_items() -> list[dict[str, Any]]:
    return [
        {
            "part_id": "c8205",
            "part_number": "C8205",
            "name": "Standard Straight 350mm",
            "brand_id": "scalextric",
            "brand": "Scalextric",
            "system_id": "scalextric_sport_132",
            "system": "Scalextric Sport",
            "scale": "1:32",
            "scales": ["1:32"],
            "category": "Straight",
            "quantity_owned": 12,
            "location": "Box A",
            "notes": "Main straights",
            "updated_at": "2026-12-01 10:00:00",
        },
        {
            "part_id": "c8206",
            "part_number": "C8206",
            "name": "R2 Curve 45°",
            "brand_id": "scalextric",
            "brand": "Scalextric",
            "system_id": "scalextric_sport_132",
            "system": "Scalextric Sport",
            "scale": "1:32",
            "scales": ["1:32"],
            "category": "Curve",
            "quantity_owned": 0,
            "location": "",
            "notes": "",
            "updated_at": "",
        },
        {
            "part_id": "20571",
            "part_number": "20571",
            "name": "Carrera R1 Curve 60°",
            "brand_id": "carrera",
            "brand": "Carrera",
            "system_id": "carrera_standard_124_132",
            "system": "Carrera Digital 124/132",
            "scale": "1:24",
            "scales": ["1:24", "1:32"],
            "category": "Curve",
            "quantity_owned": 6,
            "location": "Bin 2",
            "notes": "",
            "updated_at": "2026-12-01 10:05:00",
        },
        {
            "part_id": "61602",
            "part_number": "61602",
            "name": "Carrera GO!!! Straight",
            "brand_id": "carrera",
            "brand": "Carrera",
            "system_id": "carrera_go",
            "system": "Carrera GO!!!",
            "scale": "1:43",
            "scales": ["1:43"],
            "category": "Straight",
            "quantity_owned": 4,
            "location": "Bin 3",
            "notes": "Kids track",
            "updated_at": "2026-12-01 10:10:00",
        },
    ]


def test_export_csv_full_collection_utf8_bom(tmp_path: Path) -> None:
    """CSV export writes UTF-8 with BOM and all 10 required columns."""
    items = InventoryExporter.filter_items(_sample_items(), in_stock_only=True)
    out_file = tmp_path / "full.csv"
    InventoryExporter.export_csv(out_file, items)

    raw_bytes = out_file.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")

    with out_file.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))

    assert tuple(rows[0]) == CSV_HEADERS
    assert len(rows) == 4  # header + 3 in-stock items
    assert rows[1][0] == "C8205"
    assert rows[1][6] == "12"


def test_export_csv_filtered_by_brand(tmp_path: Path) -> None:
    """CSV export filtered by Brand includes strictly that brand's items."""
    filtered = InventoryExporter.filter_items(
        _sample_items(),
        brand_id="carrera",
        in_stock_only=True,
    )
    out_file = tmp_path / "carrera.csv"
    InventoryExporter.export_csv(out_file, filtered)

    with out_file.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 2
    assert {r["Part Number"] for r in rows} == {"20571", "61602"}
    assert all(r["Brand"] == "Carrera" for r in rows)


def test_export_csv_filtered_by_brand_and_scale(tmp_path: Path) -> None:
    """CSV export filtered by Brand + Scale isolates matching records accurately."""
    filtered = InventoryExporter.filter_items(
        _sample_items(),
        brand_id="scalextric",
        scale="1:32",
        in_stock_only=True,
    )
    out_file = tmp_path / "scalextric_132.csv"
    InventoryExporter.export_csv(out_file, filtered)

    with out_file.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 1
    assert rows[0]["Part Number"] == "C8205"
    assert rows[0]["Scale"] == "1:32"
    assert rows[0]["Quantity Owned"] == "12"


def test_export_json_structure_and_metadata(tmp_path: Path) -> None:
    """JSON export writes structured metadata (ModuSlot app, timestamp, filter_criteria, items)."""
    criteria = {"brand_id": "carrera", "scale": "1:43", "in_stock_only": True}
    filtered = InventoryExporter.filter_items(_sample_items(), **criteria)
    out_file = tmp_path / "carrera_143.json"
    InventoryExporter.export_json(out_file, filtered, filter_criteria=criteria)

    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["app"] == "ModuSlot"
    assert "timestamp" in payload
    assert payload["filter_criteria"] == criteria
    assert payload["item_count"] == 1
    assert payload["total_pieces"] == 4
    assert payload["items"][0]["part_number"] == "61602"
    assert payload["items"][0]["quantity_owned"] == 4


def test_export_dialog_interactive_scopes_and_export(qtbot: QtBot, tmp_path: Path) -> None:
    """InventoryExportDialog toggles scope controls, updates path, and exports CSV/JSON."""
    paths.set_runtime_root(tmp_path)
    try:
        engine = InventoryEngine(db_path=tmp_path / "data" / "inventory.db")
        engine.set_quantity("c8205", _sample_items()[0], 8, location="Box A")
        engine.set_quantity("61602", _sample_items()[3], 3, location="Bin 3")

        dialog = InventoryExportDialog(engine, initial_brand_id="scalextric", initial_scale="1:32")
        qtbot.addWidget(dialog)

        assert dialog.selected_scope() == SCOPE_BRAND_SCALE
        assert dialog.brand_combo.isEnabled() is True
        assert dialog.scale_combo.isEnabled() is True

        # Switch to JSON format -> path updates suffix
        dialog.radio_json.setChecked(True)
        assert dialog.selected_format() == "json"
        assert dialog.path_edit.text().endswith(".json")

        written = dialog.perform_export()
        assert written.is_file()
        assert dialog.exported_count == 1
        data = json.loads(written.read_text(encoding="utf-8"))
        assert data["items"][0]["part_number"] == "C8205"

        # Switch to Brand scope and All scope
        dialog.radio_scope_brand.setChecked(True)
        assert dialog.selected_scope() == SCOPE_BRAND
        assert dialog.scale_combo.isEnabled() is False

        dialog.radio_scope_all.setChecked(True)
        assert dialog.selected_scope() == SCOPE_ALL
        assert dialog.brand_combo.isEnabled() is False
        dialog.radio_csv.setChecked(True)
        csv_path = dialog.perform_export()
        assert csv_path.is_file()
        assert dialog.exported_count == 2
        assert dialog.exported_path == csv_path

        # Custom path via _on_accept with empty path falls back to default path
        dialog.path_edit.clear()
        dialog._on_accept()
        assert dialog.exported_path is not None
        assert dialog.exported_path.is_file()

        engine.teardown()
    finally:
        paths.set_runtime_root(None)


def test_export_dialog_browse_updates_custom_path(
    qtbot: QtBot,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Browsing for a custom file sets the path and preserves suffix on format toggle."""
    paths.set_runtime_root(tmp_path)
    try:
        engine = InventoryEngine(db_path=tmp_path / "data" / "inventory.db")
        engine.set_quantity("c8205", _sample_items()[0], 2)

        dialog = InventoryExportDialog(engine, initial_brand_id="scalextric")
        qtbot.addWidget(dialog)
        assert dialog.selected_scope() == SCOPE_BRAND

        custom_target = tmp_path / "my_collection.csv"
        monkeypatch.setattr(
            "modules.inventory.export_dialog.QFileDialog.getSaveFileName",
            lambda *_a, **_kw: (str(custom_target), "CSV Files (*.csv)"),
        )
        dialog.browse_button.click()
        assert dialog.path_edit.text() == str(custom_target)

        dialog.radio_json.setChecked(True)
        assert dialog.path_edit.text() == str(custom_target.with_suffix(".json"))

        engine.teardown()
    finally:
        paths.set_runtime_root(None)
