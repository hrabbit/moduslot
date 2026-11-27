"""UI and math tests for SpacePropertiesDock and SegmentMiniPreview."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QMouseEvent
from pytestqt.qtbot import QtBot

from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument
from modules.spaces.properties_dock import SpacePropertiesDock


def test_properties_dock_anchor_flip_and_apply_transform(qtbot: QtBot) -> None:
    doc = SpaceDocument()
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(500.0, 0.0))
    seg = doc.add_segment(h1.id, h2.id)

    dock = SpacePropertiesDock()
    qtbot.addWidget(dock)
    dock.resize(300, 500)
    dock.show()

    dock.load_segment(doc, seg.id, h1.id)
    assert dock.active_segment_id == seg.id
    assert dock.active_anchor_id == h1.id
    assert math.isclose(dock.spin_length.value(), 500.0, abs_tol=0.1)
    assert math.isclose(dock.spin_angle.value(), 0.0, abs_tol=0.1)
    assert dock.lbl_radius.text() == "Straight"

    # Flip anchor via button -> angle flips from 0° to 180°
    flipped: list[str] = []
    dock.anchor_changed.connect(flipped.append)
    dock.btn_flip_anchor.click()
    assert dock.active_anchor_id == h2.id
    assert flipped == [h2.id]
    assert math.isclose(dock.spin_angle.value(), 180.0, abs_tol=0.1)

    # Flip back to h1 and apply new length=1000, angle=90°, bow=100mm
    dock.flip_anchor()
    assert dock.active_anchor_id == h1.id

    applied: list[tuple[str, str, float, float, float]] = []
    dock.apply_requested.connect(
        lambda sid, aid, length, ang, bow: applied.append((sid, aid, length, ang, bow))
    )
    dock.spin_length.setValue(1000.0)
    dock.spin_angle.setValue(90.0)
    dock.spin_bow.setValue(100.0)
    assert "R =" in dock.lbl_radius.text()

    dock.btn_apply.click()
    assert len(applied) == 1
    sid, aid, length, ang, bow = applied[0]
    assert sid == seg.id
    assert aid == h1.id
    assert math.isclose(length, 1000.0, abs_tol=0.1)
    assert math.isclose(ang, 90.0, abs_tol=0.1)
    assert math.isclose(bow, 100.0, abs_tol=0.1)

    # Apply transformation on document and verify h1 stayed anchored while h2 moved to (0, 1000)
    doc.transform_segment(sid, aid, length=length, angle_degrees=ang, bow_offset=bow)
    assert doc.handles[h1.id].position == Point2D(0.0, 0.0)
    assert math.isclose(doc.handles[h2.id].position.x, 0.0, abs_tol=1e-4)
    assert math.isclose(doc.handles[h2.id].position.y, 1000.0, abs_tol=1e-4)
    assert doc.segments[seg.id].is_curve is True
    assert doc.segments[seg.id].radius is not None


def test_mini_preview_click_toggles_anchor(qtbot: QtBot) -> None:
    doc = SpaceDocument()
    h1 = doc.add_handle(Point2D(0.0, 0.0))
    h2 = doc.add_handle(Point2D(400.0, 0.0))
    seg = doc.add_segment(h1.id, h2.id)

    dock = SpacePropertiesDock()
    qtbot.addWidget(dock)
    dock.resize(300, 500)
    dock.show()
    dock.load_segment(doc, seg.id, h1.id)
    qtbot.wait(20)
    dock.mini_preview.repaint()

    # Click directly on handle B's screen coordinates inside mini preview
    target = dock.mini_preview._screen_b
    click = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        target,
        target,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    dock.mini_preview.mousePressEvent(click)
    assert dock.active_anchor_id == h2.id

    dock.clear_selection()
    assert dock.active_segment_id is None
    assert dock.editor_container.isHidden()
