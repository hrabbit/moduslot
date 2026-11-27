"""Tests for single-page vector PDF technical datasheet exporter."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from pytestqt.qtbot import QtBot

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.exporters.pdf_exporter import export_part_to_pdf
from modules.parts_manager.validator import TrackPart
from modules.parts_manager.view import PartsManagerView
from slotforge.services.event_bus import EventBus


def test_export_straight_and_curved_parts_to_pdf(
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """Exporting straight, curved, and active Layer 4 parts creates valid %PDF files."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()

    straight = engine.get_part("20509")
    curved = engine.get_part("20577")
    active = engine.get_part("30347")
    powerbase = engine.get_part("30352")
    assert straight is not None and curved is not None and active is not None
    assert powerbase is not None

    straight_pdf = tmp_path / "carrera_20509_straight.pdf"
    curved_pdf = tmp_path / "carrera_20577_curve.pdf"
    active_pdf = tmp_path / "carrera_30347_active.pdf"
    powerbase_pdf = tmp_path / "carrera_30352_powerbase.pdf"

    assert export_part_to_pdf(straight, straight_pdf) is True
    assert export_part_to_pdf(TrackPart.from_dict(curved), curved_pdf) is True
    assert export_part_to_pdf(active, active_pdf) is True
    assert export_part_to_pdf(powerbase, powerbase_pdf) is True

    for pdf_path in (straight_pdf, curved_pdf, active_pdf, powerbase_pdf):
        assert pdf_path.is_file()
        raw = pdf_path.read_bytes()
        assert len(raw) > 1024
        assert raw.startswith(b"%PDF")

    # Invalid input returns False cleanly
    invalid_part: object = "invalid"
    assert export_part_to_pdf(invalid_part, tmp_path / "bad.pdf") is False


def test_view_export_selected_part_pdf_dialog_and_toasts(
    qtbot: QtBot,
    isolated_runtime_root: Path,
    tmp_path: Path,
) -> None:
    """PartsManagerView.export_selected_part_pdf handles empty state, dialog cancel, and success."""
    assert isolated_runtime_root.name == ".slotforge"
    bus = EventBus()
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    engine = PartsManagerEngine()
    engine.reload_catalog()
    view = PartsManagerView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)

    # No selection -> warning toast
    assert view.export_selected_part_pdf() is None
    assert toasts[-1][2] == "warning"

    part = engine.get_part("20577")
    assert part is not None
    view.display_part(part)

    # User cancels save dialog -> returns None without error toast
    with patch(
        "modules.parts_manager.view.QFileDialog.getSaveFileName",
        return_value=("", ""),
    ):
        assert view.export_selected_part_pdf() is None

    # User selects path via dialog -> creates PDF and emits success toast
    out_file = tmp_path / "exported_20577"
    with patch(
        "modules.parts_manager.view.QFileDialog.getSaveFileName",
        return_value=(str(out_file), "PDF Files (*.pdf)"),
    ):
        saved = view.export_selected_part_pdf()
    assert saved is not None
    saved_path = Path(saved)
    assert saved_path.suffix == ".pdf"
    assert saved_path.is_file()
    assert saved_path.read_bytes().startswith(b"%PDF")
    assert toasts[-1][2] == "success"
