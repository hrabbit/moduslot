"""Modules management preferences tab with drag-and-drop ordering and metadata card."""

from __future__ import annotations

import html
from typing import override

from PySide6.QtCore import QModelIndex, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from moduslot.core.config import ConfigManager
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.update_checker import UpdateCheckResult, UpdateCheckWorker
from moduslot.modules.base import ModuleMetadata
from moduslot.modules.loader import ModuleManager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

PINNED_CORE_MODULE_IDS: frozenset[str] = frozenset({"dashboard"})


def format_dependency_constraints(deps: dict[str, str]) -> str:
    """Format a SemVer dependency mapping as ``'mod_a (^1.0.0), mod_b (>=1.0.0)'``."""
    if not deps:
        return "None"
    return ", ".join(f"{dep_id} ({spec})" for dep_id, spec in deps.items())


class ModulesTab(QWidget):
    """Preferences tab for enabling, disabling, reordering, and inspecting modules."""

    module_order_changed = Signal(list)

    def __init__(
        self,
        module_manager: ModuleManager | None = None,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ModulesPreferencesTab")

        self._module_manager = module_manager
        self._config_manager = config_manager
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._i18n = i18n if i18n is not None else get_i18n()
        self._metadata_by_id: dict[str, ModuleMetadata] = {}
        self._update_results: dict[str, UpdateCheckResult] = {}
        self._active_worker: UpdateCheckWorker | None = None
        self._populating = False

        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        # Left pane: reorderable module list with enable/disable checkboxes
        left_column = QVBoxLayout()
        left_header_row = QHBoxLayout()
        left_header_row.setContentsMargins(0, 0, 0, 0)
        left_header = QLabel("Installed Modules (drag to reorder sidebar):", self)
        left_header_row.addWidget(left_header)
        left_header_row.addStretch(1)
        self.help_button = HelpLinkButton(
            "preferences_reference",
            self._i18n.t(
                "help.preferences.modules.topic",
                default=("Open Preferences help for enabling, disabling, and reordering modules."),
            ),
            event_bus=self._event_bus,
            i18n=self._i18n,
            parent=self,
        )
        left_header_row.addWidget(self.help_button)
        left_column.addLayout(left_header_row)

        self.module_list = QListWidget(self)
        self.module_list.setObjectName("modules_order_list")
        self.module_list.setUniformItemSizes(True)
        self.module_list.setSpacing(2)
        self.module_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.module_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.module_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        attach_help_tooltip_key(
            self.module_list,
            "help.preferences.modules.list",
            "Check or uncheck modules to enable or disable them, and drag entries up or down to "
            "reorder the left navigation sidebar.",
            i18n=self._i18n,
        )
        left_column.addWidget(self.module_list, 1)
        root_layout.addLayout(left_column, 1)

        # Right pane: metadata summary card
        self.summary_card = QFrame(self)
        self.summary_card.setObjectName("module_summary_card")
        self.summary_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.summary_card.setFrameShape(QFrame.Shape.StyledPanel)
        card_layout = QFormLayout(self.summary_card)
        card_layout.setContentsMargins(12, 12, 12, 12)
        card_layout.setSpacing(8)

        self.id_value = QLabel("-", self.summary_card)
        self.name_value = QLabel("-", self.summary_card)
        self.version_value = QLabel("-", self.summary_card)
        self.author_value = QLabel("-", self.summary_card)
        self.description_value = QLabel("-", self.summary_card)
        self.description_value.setWordWrap(True)
        self.dependencies_value = QLabel("-", self.summary_card)
        self.dependencies_value.setWordWrap(True)
        self.soft_dependencies_value = QLabel("-", self.summary_card)
        self.soft_dependencies_value.setWordWrap(True)
        self.url_value = QLabel("-", self.summary_card)
        self.url_value.setObjectName("module_url_label")
        self.url_value.setWordWrap(True)
        self.url_value.setOpenExternalLinks(True)
        self.url_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.url_value.setEnabled(False)

        self.check_updates_btn = QPushButton("Check for Updates", self.summary_card)
        self.check_updates_btn.setObjectName("module_check_updates_btn")
        self.check_updates_btn.setEnabled(False)
        attach_help_tooltip_key(
            self.check_updates_btn,
            "help.preferences.modules.check_updates",
            "Check the selected module's configured repository URL for a newer release.",
            i18n=self._i18n,
        )
        self.check_updates_btn.clicked.connect(self._on_check_updates_clicked)

        self.update_status_label = QLabel("", self.summary_card)
        self.update_status_label.setObjectName("module_update_status_label")
        self.update_status_label.setWordWrap(True)
        self.update_status_label.setOpenExternalLinks(True)
        self.update_status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction
        )

        self.error_value = QLabel("", self.summary_card)
        self.error_value.setObjectName("module_error_label")
        self.error_value.setWordWrap(True)
        self.error_value.setStyleSheet("color: #EF4444; font-weight: 600;")
        self.error_value.setVisible(False)

        card_layout.addRow("ID:", self.id_value)
        card_layout.addRow("Name:", self.name_value)
        card_layout.addRow("Version:", self.version_value)
        card_layout.addRow("Author:", self.author_value)
        card_layout.addRow("Description:", self.description_value)
        card_layout.addRow("Dependencies:", self.dependencies_value)
        card_layout.addRow("Soft Dependencies:", self.soft_dependencies_value)
        card_layout.addRow("Homepage / Repo:", self.url_value)
        card_layout.addRow("Updates:", self.check_updates_btn)
        card_layout.addRow("", self.update_status_label)
        card_layout.addRow(self.error_value)

        root_layout.addWidget(self.summary_card, 1)

        self.module_list.currentItemChanged.connect(self._on_selection_changed)
        self.module_list.itemSelectionChanged.connect(self._on_item_selection_changed)
        self.module_list.itemChanged.connect(self._on_item_changed)
        self.module_list.model().rowsMoved.connect(self._on_rows_moved)

        if self._module_manager is not None:
            self.populate_modules()

    @override
    def showEvent(self, event: QShowEvent) -> None:
        """Ensure the module registry is populated and item geometry is recalculated."""
        super().showEvent(event)
        if self.module_list.count() == 0 and self._module_manager is not None:
            self.populate_modules()
        self.module_list.doItemsLayout()

    def _collect_from_manager(self) -> list[ModuleMetadata]:
        if self._module_manager is None:
            return []
        by_id: dict[str, ModuleMetadata] = dict(self._module_manager.get_discovered_modules())
        for mod_id, module in self._module_manager.get_all_modules().items():
            by_id.setdefault(mod_id, module.metadata)
        if not by_id:
            for meta in self._module_manager.discover_modules():
                by_id.setdefault(meta.id, meta)
        return list(by_id.values())

    def populate_modules(
        self,
        modules: list[ModuleMetadata] | None = None,
        enabled_order: list[str] | None = None,
        disabled: list[str] | None = None,
    ) -> None:
        """Populate the module list respecting saved ``enabled_order`` and ``disabled`` sets.

        Core pinned modules (such as ``dashboard``) are excluded so they cannot be
        disabled or reordered out of their anchored position.
        """
        raw_modules = self._collect_from_manager() if modules is None else modules
        resolved_modules = [m for m in raw_modules if m.id not in PINNED_CORE_MODULE_IDS]

        if (enabled_order is None or disabled is None) and self._config_manager is not None:
            modules_cfg = self._config_manager.load_config().get("modules", {})
            if enabled_order is None:
                enabled_order = list(modules_cfg.get("enabled_order", []))
            if disabled is None:
                disabled = list(modules_cfg.get("disabled", []))

        self._populating = True
        try:
            self.module_list.clear()
            self._metadata_by_id = {meta.id: meta for meta in resolved_modules}
            disabled_set = set(disabled or [])

            ordered_ids: list[str] = []
            for mod_id in enabled_order or []:
                if mod_id in self._metadata_by_id and mod_id not in ordered_ids:
                    ordered_ids.append(mod_id)
            for meta in resolved_modules:
                if meta.id not in ordered_ids:
                    ordered_ids.append(meta.id)

            for mod_id in ordered_ids:
                meta = self._metadata_by_id[mod_id]
                error_reason = self._get_module_error_reason(mod_id)
                label_text = f"{meta.name}  [v{meta.version}]"
                if error_reason:
                    label_text = f"{label_text}  [Error]"
                item = QListWidgetItem(label_text)
                if error_reason:
                    item.setToolTip(error_reason)
                item.setSizeHint(QSize(0, 34))
                item.setData(Qt.ItemDataRole.UserRole, meta.id)
                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsDragEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsEnabled
                )
                state = Qt.CheckState.Unchecked if mod_id in disabled_set else Qt.CheckState.Checked
                item.setCheckState(state)
                self.module_list.addItem(item)

            if self.module_list.count() > 0:
                self.module_list.setCurrentRow(0)
                self._update_summary_card(self.module_list.item(0))
            else:
                self._clear_summary_card()
        finally:
            self._populating = False

    def set_module_checked(self, module_id: str, checked: bool) -> bool:
        """Programmatically set the checkbox state for ``module_id`` without emitting signals."""
        self._populating = True
        try:
            for row in range(self.module_list.count()):
                item = self.module_list.item(row)
                if item.data(Qt.ItemDataRole.UserRole) == module_id:
                    item.setCheckState(
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                    )
                    return True
            return False
        finally:
            self._populating = False

    def move_module(self, from_row: int, to_row: int) -> bool:
        """Programmatically move a module row and emit ``module_order_changed``."""
        count = self.module_list.count()
        if not (0 <= from_row < count and 0 <= to_row < count) or from_row == to_row:
            return False
        item = self.module_list.takeItem(from_row)
        self.module_list.insertItem(to_row, item)
        self.module_list.setCurrentRow(to_row)
        self._emit_order_changed()
        return True

    def get_ordered_module_ids(self) -> list[str]:
        """Return all module IDs in their current visual order."""
        ids: list[str] = []
        for row in range(self.module_list.count()):
            item = self.module_list.item(row)
            mod_id = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(mod_id, str):
                ids.append(mod_id)
        return ids

    def get_enabled_order(self) -> list[str]:
        """Return checked (enabled) module IDs in their current visual order."""
        enabled: list[str] = []
        for row in range(self.module_list.count()):
            item = self.module_list.item(row)
            mod_id = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(mod_id, str) and item.checkState() == Qt.CheckState.Checked:
                enabled.append(mod_id)
        return enabled

    def get_disabled_ids(self) -> list[str]:
        """Return unchecked (disabled) module IDs."""
        disabled: list[str] = []
        for row in range(self.module_list.count()):
            item = self.module_list.item(row)
            mod_id = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(mod_id, str) and item.checkState() != Qt.CheckState.Checked:
                disabled.append(mod_id)
        return disabled

    def export_config(self) -> dict[str, list[str]]:
        """Export current ordering and enable/disable state for ``modules`` config."""
        return {
            "enabled_order": self.get_enabled_order(),
            "disabled": self.get_disabled_ids(),
        }

    def _on_selection_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        self._update_summary_card(current)

    def _on_item_selection_changed(self) -> None:
        selected = self.module_list.selectedItems()
        self._update_summary_card(selected[0] if selected else self.module_list.currentItem())

    def _on_item_changed(self, _item: QListWidgetItem) -> None:
        if not self._populating:
            self._emit_order_changed()

    def _on_rows_moved(
        self,
        _parent: QModelIndex,
        _start: int,
        _end: int,
        _destination: QModelIndex,
        _row: int,
    ) -> None:
        if not self._populating:
            self._emit_order_changed()

    def _emit_order_changed(self) -> None:
        self.module_order_changed.emit(self.get_enabled_order())

    def _resolve_metadata(self, mod_id: str) -> ModuleMetadata | None:
        meta = self._metadata_by_id.get(mod_id)
        if meta is not None or self._module_manager is None:
            return meta
        loaded = self._module_manager.get_module(mod_id)
        if loaded is not None:
            return loaded.metadata
        return self._module_manager.get_discovered_modules().get(mod_id)

    def _get_module_error_reason(self, mod_id: str) -> str | None:
        if self._module_manager is None:
            return None
        reason = self._module_manager.get_disabled_modules().get(mod_id)
        if reason and reason != "Disabled by user":
            return reason
        return None

    def _current_selected_metadata(self) -> ModuleMetadata | None:
        item = self.module_list.currentItem()
        if item is None:
            return None
        mod_id = item.data(Qt.ItemDataRole.UserRole)
        return self._resolve_metadata(mod_id) if isinstance(mod_id, str) else None

    def _create_update_worker(self, meta: ModuleMetadata) -> UpdateCheckWorker:
        return UpdateCheckWorker(meta, parent=self)

    def _on_check_updates_clicked(self) -> None:
        meta = self._current_selected_metadata()
        if meta is None or not meta.update_url:
            return
        if self._active_worker is not None and self._active_worker.isRunning():
            return
        self.check_updates_btn.setEnabled(False)
        self.update_status_label.setText("Checking for updates...")
        worker = self._create_update_worker(meta)
        worker.finished_check.connect(self._on_update_check_finished)
        worker.finished.connect(self._on_worker_thread_finished)
        self._active_worker = worker
        worker.start()

    def _on_worker_thread_finished(self) -> None:
        self._active_worker = None
        meta = self._current_selected_metadata()
        self.check_updates_btn.setEnabled(bool(meta is not None and meta.update_url))

    def _on_update_check_finished(self, result: object) -> None:
        if not isinstance(result, UpdateCheckResult):
            return
        self._update_results[result.module_id] = result
        meta = self._current_selected_metadata()
        if meta is not None and meta.id == result.module_id:
            self._render_update_status(result)
            self.check_updates_btn.setEnabled(bool(meta.update_url))

    def _render_update_status(self, result: UpdateCheckResult | None) -> None:
        if result is None:
            self.update_status_label.setText("")
            return
        if result.error:
            self.update_status_label.setStyleSheet("color: #F59E0B;")
            self.update_status_label.setText(f"Update check failed: {result.error}")
            return
        if result.update_available and result.latest_version:
            self.update_status_label.setStyleSheet("color: #38BDF8; font-weight: 600;")
            escaped_ver = html.escape(result.latest_version)
            if result.release_url:
                escaped_url = html.escape(result.release_url, quote=True)
                self.update_status_label.setText(
                    f'<a href="{escaped_url}">Update available: v{escaped_ver}</a>'
                )
            else:
                self.update_status_label.setText(f"Update available: v{escaped_ver}")
            return
        self.update_status_label.setStyleSheet("")
        self.update_status_label.setText(f"Up to date (v{result.current_version})")

    @override
    def closeEvent(self, event: QCloseEvent) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            self._active_worker.wait(2000)
        super().closeEvent(event)

    def _update_summary_card(self, item: QListWidgetItem | None) -> None:
        if item is None:
            self._clear_summary_card()
            return
        mod_id = item.data(Qt.ItemDataRole.UserRole)
        meta = self._resolve_metadata(mod_id) if isinstance(mod_id, str) else None
        if meta is None:
            self._clear_summary_card()
            return
        self.id_value.setText(meta.id)
        self.name_value.setText(meta.name)
        self.version_value.setText(meta.version)
        self.author_value.setText(meta.author or "Unknown")
        self.description_value.setText(meta.description or "No description provided.")
        self.dependencies_value.setText(format_dependency_constraints(meta.dependencies))
        self.soft_dependencies_value.setText(format_dependency_constraints(meta.soft_dependencies))
        if meta.url:
            escaped_url = html.escape(meta.url, quote=True)
            self.url_value.setText(f'<a href="{escaped_url}">{escaped_url}</a>')
            self.url_value.setEnabled(True)
        else:
            self.url_value.setText("-")
            self.url_value.setEnabled(False)

        worker_busy = self._active_worker is not None and self._active_worker.isRunning()
        self.check_updates_btn.setEnabled(bool(meta.update_url) and not worker_busy)
        self._render_update_status(self._update_results.get(meta.id))

        error_reason = self._get_module_error_reason(meta.id)
        if error_reason:
            self.error_value.setText(f"Dependency Error: {error_reason}")
            self.error_value.setVisible(True)
        else:
            self.error_value.setText("")
            self.error_value.setVisible(False)

    def _clear_summary_card(self) -> None:
        for label in (
            self.id_value,
            self.name_value,
            self.version_value,
            self.author_value,
            self.description_value,
            self.dependencies_value,
            self.soft_dependencies_value,
            self.url_value,
        ):
            label.setText("-")
        self.url_value.setEnabled(False)
        self.check_updates_btn.setEnabled(False)
        self.update_status_label.setText("")
        self.error_value.setText("")
        self.error_value.setVisible(False)
