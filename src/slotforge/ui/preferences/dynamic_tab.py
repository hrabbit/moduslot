"""Dynamic module-contributed preferences container tab."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QTabWidget, QVBoxLayout, QWidget

from slotforge.modules.base import BaseModule


class ModulePreferencesTab(QWidget):
    """Hosts dynamic preference widgets contributed by enabled modules in sidebar order."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ModulePreferencesTab")

        self._cached_widgets: dict[str, QWidget] = {}
        self._active_module_ids: list[str] = []

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(8)

        self.sub_tabs = QTabWidget(self)
        self.sub_tabs.setObjectName("module_preferences_sub_tabs")

        self.empty_label = QLabel(
            "No active modules provide additional preference panels.",
            self,
        )
        self.empty_label.setObjectName("module_preferences_empty_label")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setProperty("role", "secondary")

        root_layout.addWidget(self.sub_tabs, 1)
        root_layout.addWidget(self.empty_label, 1)
        self.sub_tabs.hide()

    @property
    def active_module_ids(self) -> list[str]:
        """Return the ordered list of module IDs currently displayed as sub-tabs."""
        return list(self._active_module_ids)

    def rebuild_panes(
        self,
        ordered_enabled_ids: list[str],
        modules_by_id: dict[str, BaseModule],
    ) -> None:
        """Rebuild sub-tabs for enabled modules matching ``ordered_enabled_ids``."""
        while self.sub_tabs.count() > 0:
            widget = self.sub_tabs.widget(0)
            self.sub_tabs.removeTab(0)
            if widget is not None:
                widget.setParent(self)
                widget.hide()

        self._active_module_ids.clear()
        for mod_id in ordered_enabled_ids:
            module = modules_by_id.get(mod_id)
            if module is None:
                continue

            pane = self._cached_widgets.get(mod_id)
            if pane is None:
                pane = module.get_preference_widget()
                if pane is not None:
                    self._cached_widgets[mod_id] = pane

            if pane is not None:
                self.sub_tabs.addTab(pane, module.metadata.name)
                pane.show()
                self._active_module_ids.append(mod_id)

        has_tabs = self.sub_tabs.count() > 0
        self.sub_tabs.setVisible(has_tabs)
        self.empty_label.setVisible(not has_tabs)
