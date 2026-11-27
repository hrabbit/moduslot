"""Unit tests for the single-page vector PDF blueprint exporter."""

from __future__ import annotations

from pathlib import Path

from modules.spaces.exporters.pdf_exporter import SpaceBlueprintPdfExporter
from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument


def test_pdf_exporter_generates_valid_single_page_blueprint(
    tmp_path: Path,
    qtbot,
) -> None:
    del qtbot
    doc = SpaceDocument(name="Main Track Room", metadata={"notes": "Basement concrete slab"})
    # Outer perimeter with one curved wall
    h1 = doc.add_handle(Point2D(-1500.0, -1000.0))
    h2 = doc.add_handle(Point2D(1500.0, -1000.0))
    h3 = doc.add_handle(Point2D(1500.0, 1000.0))
    h4 = doc.add_handle(Point2D(-1500.0, 1000.0))
    doc.add_segment(h1.id, h2.id, is_curve=True, bow_offset=-250.0)
    doc.add_segment(h2.id, h3.id)
    doc.add_segment(h3.id, h4.id)
    doc.add_segment(h4.id, h1.id)

    # Interior support pillar hole
    p1 = doc.add_handle(Point2D(-200.0, -200.0))
    p2 = doc.add_handle(Point2D(200.0, -200.0))
    p3 = doc.add_handle(Point2D(200.0, 200.0))
    p4 = doc.add_handle(Point2D(-200.0, 200.0))
    doc.add_segment(p1.id, p2.id)
    doc.add_segment(p2.id, p3.id)
    doc.add_segment(p3.id, p4.id)
    doc.add_segment(p4.id, p1.id)

    out_pdf = tmp_path / "blueprints" / "main_track_room.pdf"
    exporter = SpaceBlueprintPdfExporter(dpi=150)
    ok = exporter.export(doc, out_pdf, source_file_path=tmp_path / "main_track_room.json")

    assert ok is True
    assert out_pdf.is_file()
    raw = out_pdf.read_bytes()
    assert raw.startswith(b"%PDF-")
    assert b"%%EOF" in raw
    assert len(raw) > 1000
    # Single-page PDF check: /Type /Pages ... /Count 1
    assert b"/Count 1" in raw


def test_pdf_exporter_handles_empty_document(tmp_path: Path, qtbot) -> None:
    del qtbot
    doc = SpaceDocument(name="Empty Space")
    out_pdf = tmp_path / "empty.pdf"
    exporter = SpaceBlueprintPdfExporter(dpi=150)
    assert exporter.export(doc, out_pdf) is True
    raw = out_pdf.read_bytes()
    assert raw.startswith(b"%PDF-")
    assert b"/Count 1" in raw
