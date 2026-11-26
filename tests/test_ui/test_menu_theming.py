"""Unit tests verifying QMenu gutter geometry and icon/indicator alignment in QSS."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from slotforge.core.theme import ThemeManager


def _extract_qss_block(qss: str, selector: str) -> dict[str, str]:
    """Extract property -> value declarations for an exact QSS selector block."""
    pattern = re.compile(rf"{re.escape(selector)}\s*\{{([^}}]*)\}}", re.MULTILINE)
    match = pattern.search(qss)
    assert match is not None, f"Selector {selector!r} not found in compiled QSS"

    declarations: dict[str, str] = {}
    for raw_line in match.group(1).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("/*") or ":" not in line:
            continue
        prop, val = line.split(":", 1)
        declarations[prop.strip()] = val.strip().rstrip(";").strip()
    return declarations


@pytest.mark.parametrize(
    "color_mode",
    ["Dark", "Light", "High Contrast", "Nordic Frost", "Cyberpunk Neon"],
)
def test_qmenu_icon_and_indicator_share_identical_gutter_geometry(
    color_mode: str,
    isolated_runtime_root: Path,
) -> None:
    """QMenu::icon and QMenu::indicator must align on the exact same left/top/size column."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    qss = manager.compile_qss("Modern", color_mode)

    icon_rules = _extract_qss_block(qss, "QMenu::icon")
    indicator_rules = _extract_qss_block(qss, "QMenu::indicator")

    for prop in ("position", "left", "top", "width", "height"):
        assert prop in icon_rules, f"Missing {prop!r} on QMenu::icon"
        assert prop in indicator_rules, f"Missing {prop!r} on QMenu::indicator"
        assert icon_rules[prop] == indicator_rules[prop], (
            f"Mismatch on {prop!r}: QMenu::icon={icon_rules[prop]!r} "
            f"vs QMenu::indicator={indicator_rules[prop]!r}"
        )

    assert icon_rules["position"] == "absolute"
    assert icon_rules["left"] == "8px"
    assert icon_rules["top"] == "6px"
    assert icon_rules["width"] == "16px"
    assert icon_rules["height"] == "16px"


def test_qmenu_container_item_and_separator_rules(isolated_runtime_root: Path) -> None:
    """QMenu reserves a 32px left gutter and styles hover, disabled, checked, and separator."""
    assert isolated_runtime_root.name == ".slotforge"
    manager = ThemeManager()
    qss = manager.compile_qss("Modern", "Dark")

    menu_rules = _extract_qss_block(qss, "QMenu")
    assert menu_rules["border-radius"] == "6px"
    assert menu_rules["padding"] == "4px"

    item_rules = _extract_qss_block(qss, "QMenu::item")
    assert item_rules["padding"] == "6px 28px 6px 32px"
    assert item_rules["margin"] == "1px 4px"
    assert item_rules["border-radius"] == "4px"

    selected_rules = _extract_qss_block(qss, "QMenu::item:selected")
    assert selected_rules["background-color"] == "#1F2937"
    assert selected_rules["color"] == "#F9FAFB"

    disabled_rules = _extract_qss_block(qss, "QMenu::item:disabled")
    assert disabled_rules["color"] == "#9CA3AF"

    checked_rules = _extract_qss_block(qss, "QMenu::indicator:checked")
    assert "checkmark.svg" in checked_rules["image"]

    separator_rules = _extract_qss_block(qss, "QMenu::separator")
    assert separator_rules["height"] == "1px"
    assert separator_rules["margin"] == "4px 8px"
