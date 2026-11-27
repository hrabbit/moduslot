"""Real-time net area and boundary validation status pill for the Spaces module."""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from slotforge.core.config import ConfigManager, get_config_manager
from slotforge.core.theme import ThemeManager, get_theme_manager
from slotforge.services.event_bus import EventBus, get_event_bus

MM2_PER_M2 = 1_000_000.0
MM2_PER_SQIN = 645.16
SQIN_PER_SQFT = 144.0


def format_area(area_mm2: float, unit_system: str = "metric") -> str:
    """Format an area in mm² according to the active Metric or Imperial unit preference."""
    safe_area = max(0.0, float(area_mm2))
    normalized = unit_system.strip().lower()
    if normalized in {"imperial", "in", "inch", "inches", "ft", "sqft", "us"}:
        sq_in = safe_area / MM2_PER_SQIN
        if sq_in >= SQIN_PER_SQFT:
            return f"{sq_in / SQIN_PER_SQFT:.2f} sq ft"
        return f"{sq_in:.1f} sq in"

    if safe_area >= MM2_PER_M2:
        return f"{safe_area / MM2_PER_M2:.2f} m²"
    return f"{safe_area:.0f} mm²"


class SpacesAreaStatusWidget(QFrame):
    """Status bar pill displaying real-time net space area or boundary warning."""

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        theme_manager: ThemeManager | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("spaces_area_status_badge")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(20)

        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        self._is_valid: bool = False
        self._net_area_mm2: float = 0.0
        self._error_reason: str = "incomplete"

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(4)

        self.text_label = QLabel("⚠️ Incomplete Space", self)
        self.text_label.setObjectName("spaces_area_status_label")
        layout.addWidget(self.text_label)

        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self._event_bus.units_changed.connect(self._on_units_changed)
        self._event_bus.preferences_updated.connect(self._on_preferences_updated)

        self.update_status(is_valid=False, net_area_mm2=0.0, error_reason="incomplete")

    @property
    def is_valid(self) -> bool:
        """Return True if the last reported space geometry was valid and closed."""
        return self._is_valid

    @property
    def net_area_mm2(self) -> float:
        """Return the last reported net usable area in square millimeters."""
        return self._net_area_mm2

    @property
    def text(self) -> str:
        """Return the current visible status chip text."""
        return self.text_label.text()

    def _get_unit_system(self) -> str:
        raw = self._config_manager.get("general", "unit_system", None)
        if raw is None:
            raw = self._config_manager.get("general", "units", "metric")
        return str(raw) if raw is not None else "metric"

    def _apply_style(self) -> None:
        if not shiboken6.isValid(self):
            return
        tokens = self._theme_manager.get_tokens()
        bg_card = tokens.get("bg_card", "#1F2937")
        border_subtle = tokens.get("border_subtle", "#374151")
        text_primary = tokens.get("text_primary", "#F9FAFB")
        accent_warning = tokens.get("accent_warning", "#F59E0B")

        text_color = text_primary if self._is_valid else accent_warning
        border_color = border_subtle if self._is_valid else accent_warning
        self.setStyleSheet(
            f"QFrame#spaces_area_status_badge {{"
            f" background-color: {bg_card};"
            f" border: 1px solid {border_color};"
            f" border-radius: 3px;"
            f" padding: 0px;"
            f"}}"
        )
        self.text_label.setStyleSheet(
            f"QLabel#spaces_area_status_label {{"
            f" background-color: transparent;"
            f" border: none;"
            f" color: {text_color};"
            f" font-weight: 600;"
            f" padding: 0px;"
            f"}}"
        )

    def _on_theme_changed(self, *_args: object) -> None:
        self._apply_style()

    def _on_units_changed(self, _unit: str) -> None:
        if shiboken6.isValid(self):
            self.update_status(self._is_valid, self._net_area_mm2, self._error_reason)

    def _on_preferences_updated(self, _config: dict[str, object]) -> None:
        if shiboken6.isValid(self):
            self.update_status(self._is_valid, self._net_area_mm2, self._error_reason)

    def update_status(
        self,
        is_valid: bool,
        net_area_mm2: float,
        error_reason: str = "",
    ) -> None:
        """Update the badge text, tooltip, and theme coloring for the current space state."""
        self._is_valid = bool(is_valid)
        self._net_area_mm2 = max(0.0, float(net_area_mm2))
        self._error_reason = error_reason.strip()

        if self._is_valid:
            formatted = format_area(self._net_area_mm2, self._get_unit_system())
            self.text_label.setText(f"Area: {formatted}")
            self.setToolTip(f"Net enclosed space area: {formatted}")
        else:
            lowered = self._error_reason.lower()
            if "invalid" in lowered or "intersect" in lowered:
                self.text_label.setText("⛔ Invalid Boundary")
                self.setToolTip("Space boundary is self-intersecting or invalid.")
            elif not self._error_reason or "incomplete" in lowered or "open" in lowered:
                self.text_label.setText("⚠️ Incomplete Space")
                self.setToolTip("Close all boundary loops to calculate usable area.")
            else:
                self.text_label.setText(f"⚠️ {self._error_reason}")
                self.setToolTip(self._error_reason)

        self._apply_style()
