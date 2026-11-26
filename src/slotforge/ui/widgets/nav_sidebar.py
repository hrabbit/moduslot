"""Fixed 56px vertical navigation rail with active electric-blue strip indicator."""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QToolButton, QVBoxLayout, QWidget

from slotforge.core.theme import ThemeManager, get_theme_manager
from slotforge.ui.icons import IconManager, get_icon_manager

SIDEBAR_WIDTH_PX = 56
SIDEBAR_ICON_SIZE = QSize(22, 22)
ACTIVE_STRIP_COLOR = "#38BDF8"


def _build_button_styles(tokens: dict[str, str]) -> tuple[str, str]:
    """Build theme-aware ``(inactive_qss, active_qss)`` stylesheets for sidebar buttons."""
    bg_card = tokens.get("bg_card", "#1F2937")
    text_primary = tokens.get("text_primary", "#F9FAFB")
    text_secondary = tokens.get("text_secondary", "#9CA3AF")
    strip_color = tokens.get("border_focused", ACTIVE_STRIP_COLOR)

    inactive = (
        "QToolButton {"
        "  border: none;"
        "  border-left: 3px solid transparent;"
        "  background-color: transparent;"
        f"  color: {text_secondary};"
        "  font-weight: 600;"
        "  padding: 6px;"
        "}"
        "QToolButton:hover {"
        f"  background-color: {bg_card};"
        f"  color: {text_primary};"
        "}"
    )
    active = (
        "QToolButton {"
        "  border: none;"
        f"  border-left: 3px solid {strip_color};"
        f"  background-color: {bg_card};"
        f"  color: {text_primary};"
        "  font-weight: 600;"
        "  padding: 6px;"
        "}"
    )
    return inactive, active


class NavSidebar(QWidget):
    """56px fixed-width left navigation sidebar for switching active modules."""

    module_selected = Signal(str)
    preferences_requested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        icon_manager: IconManager | None = None,
        theme_manager: ThemeManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("NavSidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(SIDEBAR_WIDTH_PX)
        self._icon_manager = icon_manager if icon_manager is not None else get_icon_manager()
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._inactive_btn_style, self._active_btn_style = _build_button_styles(
            self._theme_manager.get_tokens()
        )

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 8, 0, 8)
        self._layout.setSpacing(4)
        self._layout.addStretch(1)

        self.preferences_button = QToolButton(self)
        self.preferences_button.setObjectName("nav_btn_preferences")
        self.preferences_button.setToolTip("Preferences (Ctrl+,)")
        self.preferences_button.setFixedSize(SIDEBAR_WIDTH_PX, 44)
        self.preferences_button.setIconSize(SIDEBAR_ICON_SIZE)
        self.preferences_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preferences_button.setStyleSheet(self._inactive_btn_style)
        self.preferences_button.clicked.connect(self.preferences_requested.emit)
        self._apply_preferences_icon()
        self._layout.addWidget(self.preferences_button)

        self._buttons: dict[str, QToolButton] = {}
        self._icon_names: dict[str, str] = {}
        self._pinned_module_ids: list[str] = []
        self._active_module_id: str | None = None

        self._icon_manager.icons_updated.connect(self._refresh_icons)
        self._theme_manager.theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _style: str, _color_mode: str) -> None:
        """Re-compute sidebar button stylesheets when the active theme palette changes."""
        if not shiboken6.isValid(self):
            return
        self._inactive_btn_style, self._active_btn_style = _build_button_styles(
            self._theme_manager.get_tokens()
        )
        self.preferences_button.setStyleSheet(self._inactive_btn_style)
        for mid, button in self._buttons.items():
            is_active = mid == self._active_module_id
            button.setStyleSheet(self._active_btn_style if is_active else self._inactive_btn_style)

    def _apply_preferences_icon(self) -> None:
        pref_icon = self._icon_manager.get_icon(
            "preferences",
            color_token="text-secondary",
            size=SIDEBAR_ICON_SIZE,
        )
        if not pref_icon.isNull():
            self.preferences_button.setIcon(pref_icon)
            self.preferences_button.setText("")
        else:
            self.preferences_button.setText("⚙")

    def _refresh_icons(self) -> None:
        """Re-tint all SVG sidebar icons when the active ThemeManager palette changes."""
        if not shiboken6.isValid(self):
            return
        self._apply_preferences_icon()
        for mid, button in self._buttons.items():
            icon_name = self._icon_names.get(mid, "")
            if icon_name and self._icon_manager.has_icon(icon_name):
                token = "text-primary" if mid == self._active_module_id else "text-secondary"
                button.setIcon(
                    self._icon_manager.get_icon(
                        icon_name,
                        color_token=token,
                        size=SIDEBAR_ICON_SIZE,
                    )
                )

    @property
    def active_module_id(self) -> str | None:
        """Return the currently highlighted module ID, if any."""
        return self._active_module_id

    @property
    def module_ids(self) -> list[str]:
        """Return registered module IDs in visual order."""
        return list(self._buttons.keys())

    @property
    def pinned_module_ids(self) -> list[str]:
        """Return module IDs permanently pinned to the top of the rail."""
        return list(self._pinned_module_ids)

    @property
    def visible_module_ids(self) -> list[str]:
        """Return registered module IDs that are currently visible in visual order."""
        return [mid for mid, btn in self._buttons.items() if not btn.isHidden()]

    def is_module_visible(self, module_id: str) -> bool:
        """Return ``True`` if ``module_id`` is registered and currently visible."""
        button = self._buttons.get(module_id)
        return button is not None and not button.isHidden()

    def add_module_button(
        self,
        module_id: str,
        icon_name: str,
        label: str,
        *,
        pinned: bool = False,
    ) -> QToolButton:
        """Register a module navigation button on the rail.

        Buttons registered with ``pinned=True`` (and the core ``dashboard`` module)
        remain anchored at the top of the navigation rail above all dynamic modules,
        including across reorder and visibility updates.
        """
        cleaned_id = module_id.strip()
        if not cleaned_id:
            msg = "module_id must be a non-empty string."
            raise ValueError(msg)
        if cleaned_id in self._buttons:
            msg = f"Module button already registered for {cleaned_id!r}."
            raise ValueError(msg)

        is_pinned = pinned or cleaned_id == "dashboard"

        button = QToolButton(self)
        button.setObjectName(f"nav_btn_{cleaned_id}")
        button.setToolTip(label or cleaned_id)
        button.setFixedSize(SIDEBAR_WIDTH_PX, 48)
        button.setIconSize(SIDEBAR_ICON_SIZE)
        button.setCursor(Qt.CursorShape.PointingHandCursor)

        icon = QIcon()
        if icon_name and self._icon_manager.has_icon(icon_name):
            icon = self._icon_manager.get_icon(
                icon_name,
                color_token="text-secondary",
                size=SIDEBAR_ICON_SIZE,
            )
        if icon.isNull():
            icon = QIcon.fromTheme(icon_name)
        if icon.isNull() and icon_name:
            icon = QIcon(icon_name)

        if not icon.isNull():
            button.setIcon(icon)
        else:
            fallback_text = (label or cleaned_id).strip()[:2].upper()
            button.setText(fallback_text)

        self._icon_names[cleaned_id] = icon_name

        button.setProperty("active", False)
        button.setProperty("pinned", is_pinned)
        button.setStyleSheet(self._inactive_btn_style)
        button.clicked.connect(lambda _checked=False, mid=cleaned_id: self._on_button_clicked(mid))

        if is_pinned:
            insert_index = len(self._pinned_module_ids)
            self._layout.insertWidget(insert_index, button)
            self._pinned_module_ids.append(cleaned_id)
            reordered: dict[str, QToolButton] = {}
            for pid in self._pinned_module_ids:
                reordered[pid] = button if pid == cleaned_id else self._buttons[pid]
            for mid, btn in self._buttons.items():
                if mid not in reordered:
                    reordered[mid] = btn
            self._buttons = reordered
        else:
            insert_index = len(self._buttons)
            self._layout.insertWidget(insert_index, button)
            self._buttons[cleaned_id] = button
        return button

    def update_visibility(self, enabled_module_ids: set[str] | list[str]) -> None:
        """Show enabled module buttons and hide disabled ones; pinned modules stay visible."""
        enabled_set = set(enabled_module_ids)
        pinned_set = set(self._pinned_module_ids)
        for mod_id, button in self._buttons.items():
            button.setVisible(mod_id in pinned_set or mod_id in enabled_set)

    def reorder_modules(self, ordered_ids: list[str]) -> None:
        """Reorder registered module buttons on the rail to match ``ordered_ids``.

        Pinned modules remain anchored at the top of the rail in their pinned order.
        """
        new_order: list[str] = [pid for pid in self._pinned_module_ids if pid in self._buttons]
        for mod_id in ordered_ids:
            if mod_id in self._buttons and mod_id not in new_order:
                new_order.append(mod_id)
        for mod_id in self._buttons:
            if mod_id not in new_order:
                new_order.append(mod_id)

        for button in self._buttons.values():
            self._layout.removeWidget(button)

        reordered: dict[str, QToolButton] = {}
        for idx, mod_id in enumerate(new_order):
            button = self._buttons[mod_id]
            self._layout.insertWidget(idx, button)
            reordered[mod_id] = button
        self._buttons = reordered

    def set_active_module(self, module_id: str) -> None:
        """Highlight the specified module button with the 3px electric blue strip."""
        if module_id not in self._buttons:
            msg = f"Unknown module_id: {module_id!r}"
            raise KeyError(msg)

        self._active_module_id = module_id
        for mid, button in self._buttons.items():
            is_active = mid == module_id
            button.setProperty("active", is_active)
            button.setStyleSheet(self._active_btn_style if is_active else self._inactive_btn_style)
            icon_name = self._icon_names.get(mid, "")
            if icon_name and self._icon_manager.has_icon(icon_name):
                token = "text-primary" if is_active else "text-secondary"
                button.setIcon(
                    self._icon_manager.get_icon(
                        icon_name,
                        color_token=token,
                        size=SIDEBAR_ICON_SIZE,
                    )
                )

    def _on_button_clicked(self, module_id: str) -> None:
        self.set_active_module(module_id)
        self.module_selected.emit(module_id)
