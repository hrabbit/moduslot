"""UI tests for PartsSpecificationsDock (Navigation & Summary Inspector)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel
from pytestqt.qtbot import QtBot

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine


def test_dock_metadata_card_without_bundled_badge_and_clear(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Dock renders part metadata card without any 'Bundled' badge and clears cleanly."""
    assert isolated_runtime_root.name == ".slotforge"
    engine = PartsManagerEngine()
    engine.reload_catalog()
    part_20577 = engine.get_part("20577")
    assert part_20577 is not None

    dock = PartsSpecificationsDock()
    qtbot.addWidget(dock)
    dock.set_part(part_20577)

    assert dock.current_part is part_20577
    assert "Carrera" in dock.part_title_label.text()
    assert "20577" in dock.part_title_label.text()
    assert "20577" in dock.qualified_id_label.text()
    assert "Part #: 20577" in dock.metadata_label.text()
    assert "Scales: 1:24, 1:32" in dock.metadata_label.text()
    assert "System: analogue, digital" in dock.metadata_label.text()

    # The "Bundled" badge/box must not exist anywhere in the dock
    assert not hasattr(dock, "origin_badge")
    all_label_texts = [lbl.text() for lbl in dock.findChildren(QLabel)]
    assert all("Bundled" not in text for text in all_label_texts)

    # Clearing resets metadata card to empty state
    dock.set_part(None)
    assert dock.current_part is None
    assert dock.part_title_label.text() == "No Part Selected"
    assert dock.qualified_id_label.text() == "Qualified ID: —"


def test_dock_anchor_navigation_buttons_emit_scroll_signals(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """Anchor navigation buttons exist with icons and emit jump signals when clicked."""
    assert isolated_runtime_root.name == ".slotforge"
    dock = PartsSpecificationsDock()
    qtbot.addWidget(dock)
    dock.show()

    assert len(dock.nav_buttons) == 5
    expected_display_labels = [
        "Schematics & Viewports",
        "Layer 1: Surface & Boundary",
        "Layer 2: Connection Ports",
        "Layer 3: Procedural Guide Slots",
        "Layer 4: Interaction & Logic",
    ]
    for btn, expected_label in zip(dock.nav_buttons, expected_display_labels, strict=True):
        assert not btn.icon().isNull()
        raw_text = btn.text()
        # No unescaped single ampersand (which Qt turns into a mnemonic / underscore)
        assert "&" not in raw_text.replace("&&", "")
        assert "_" not in raw_text
        assert btn.shortcut().isEmpty()
        assert raw_text.replace("&&", "&") == expected_label

    schematics_hits: list[bool] = []
    layer_hits: list[int] = []
    dock.jump_to_schematics_requested.connect(lambda: schematics_hits.append(True))
    dock.jump_to_layer_requested.connect(layer_hits.append)

    qtbot.mouseClick(dock.btn_nav_schematics, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(dock.btn_nav_layer1, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(dock.btn_nav_layer2, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(dock.btn_nav_layer3, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(dock.btn_nav_layer4, Qt.MouseButton.LeftButton)

    assert schematics_hits == [True]
    assert layer_hits == [1, 2, 3, 4]
