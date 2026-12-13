"""Microkernel entry point for the Physical Inventory Management module."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from modules.inventory.engine import InventoryEngine
from modules.inventory.view import InventoryView
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import get_icon_manager
from moduslot.ui.preferences.dashboard_section import ModuleDashboardPreferencesWidget

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class InventorySummaryCard(QWidget):
    """Dashboard summary card contributed by the Inventory Manager module."""

    def __init__(
        self,
        total_pieces: int,
        unique_skus: int,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("InventorySummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title_label = QLabel("Physical Inventory", self)
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        piece_word = "piece" if total_pieces == 1 else "pieces"
        self.pieces_count_label = QLabel(f"{total_pieces} {piece_word} owned", self)
        self.pieces_count_label.setObjectName("lbl_inventory_pieces_count")
        self.pieces_count_label.setProperty("role", "metric_value")
        layout.addWidget(self.pieces_count_label)

        sku_word = "unique SKU" if unique_skus == 1 else "unique SKUs"
        self.skus_count_label = QLabel(f"{unique_skus} {sku_word}", self)
        self.skus_count_label.setObjectName("lbl_inventory_skus_count")
        self.skus_count_label.setProperty("role", "muted")
        layout.addWidget(self.skus_count_label)

        layout.addStretch(1)

        self.open_button = QPushButton("Manage Inventory", self)
        self.open_button.setObjectName("btn_open_inventory")
        self.open_button.setProperty("role", "quick_launch")
        self.open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_button.clicked.connect(self._on_open_clicked)
        layout.addWidget(self.open_button)

    def _on_open_clicked(self) -> None:
        self._event_bus.active_module_changed.emit("inventory")


class InventoryModule(BaseModule):
    """Standalone Physical Inventory Management module depending solely on ``parts_manager``."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)
        self._action_export: QAction | None = None
        self._action_reset_filters: QAction | None = None
        self._action_refresh_catalog: QAction | None = None
        self._parts_engine: Any | None = None

    def _resolve_parts_engine(self) -> Any | None:
        """Resolve the upstream ``parts_manager`` engine via the bound ``ModuleManager``."""
        mgr = self.module_manager
        if mgr is None or not hasattr(mgr, "get_module"):
            return None
        parts_mod = mgr.get_module("parts_manager")
        if parts_mod is None or not hasattr(parts_mod, "get_engine"):
            return None
        return parts_mod.get_engine()

    def create_engine(self) -> BaseEngine:
        """Instantiate the decoupled ``InventoryEngine``."""
        parts_engine = self._resolve_parts_engine()
        self._parts_engine = parts_engine
        return InventoryEngine(parts_engine=parts_engine, event_bus=self._event_bus)

    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate ``InventoryView`` wired to ``engine`` and ``EventBus``."""
        if not isinstance(engine, InventoryEngine):
            msg = f"Expected InventoryEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return InventoryView(engine=engine, event_bus=self._event_bus)

    def _ensure_actions(self) -> None:
        if not isinstance(self._view, InventoryView):
            return
        if self._action_export is not None:
            return

        i18n = get_i18n()
        icons = get_icon_manager()

        self._action_export = QAction(
            icons.get_icon("file_export"),
            i18n.t("inventory.export_collection", "Export Collection"),
            self._view,
        )
        self._action_export.setToolTip("Export inventory collection to CSV or JSON")
        self._action_export.triggered.connect(self._view.open_export_dialog)

        self._action_reset_filters = QAction(
            icons.get_icon("filter"),
            i18n.t("inventory.reset_filters", "Reset Filters"),
            self._view,
        )
        self._action_reset_filters.setToolTip("Clear search text and reset all facet filters")
        self._action_reset_filters.triggered.connect(self._view.reset_filters)

        self._action_refresh_catalog = QAction(
            icons.get_icon("refresh"),
            i18n.t("inventory.refresh_catalog", "Refresh Catalog"),
            self._view,
        )
        self._action_refresh_catalog.setToolTip("Reload catalog definitions from Parts Manager")
        self._action_refresh_catalog.triggered.connect(self._view.refresh_catalog)

    def get_ribbon_groups(self) -> list[dict[str, object]]:
        """Return contextual ribbon action groups for the Inventory module."""
        self._ensure_actions()
        if (
            self._action_export is None
            or self._action_reset_filters is None
            or self._action_refresh_catalog is None
        ):
            return []
        return [
            {
                "title": "Inventory",
                "actions": [
                    self._action_export,
                    self._action_reset_filters,
                    self._action_refresh_catalog,
                ],
            }
        ]

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Contribute module actions to the host ``File`` and ``Tools`` menus."""
        self._ensure_actions()
        if (
            self._action_export is None
            or self._action_reset_filters is None
            or self._action_refresh_catalog is None
        ):
            return {}
        return {
            "File": [self._action_export],
            "Tools": [self._action_reset_filters, self._action_refresh_catalog],
        }

    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card displaying owned piece and unique SKU counts."""
        if not self.is_dashboard_widget_visible():
            return None
        total_pieces = 0
        unique_skus = 0
        if isinstance(self._engine, InventoryEngine):
            stats = self._engine.get_summary_stats()
            total_pieces = int(stats.get("total_pieces", 0))
            unique_skus = int(stats.get("unique_skus", 0))
        return InventorySummaryCard(
            total_pieces=total_pieces,
            unique_skus=unique_skus,
            event_bus=self._event_bus,
        )

    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget:
        """Return the Inventory Preferences page with Dashboard Widget visibility."""
        return ModuleDashboardPreferencesWidget(
            self.get_id(),
            config_manager=config_manager,
            event_bus=self._event_bus,
            parent=parent,
        )

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register i18n catalogs, initialize engine/view, and sync with ``parts_manager``."""
        i18n = get_i18n()
        if _I18N_DIR.is_dir():
            for lang_file in sorted(_I18N_DIR.glob("*.json")):
                if lang_file.is_file():
                    i18n.register_module_dictionary(
                        self.metadata.id,
                        lang_file.stem,
                        lang_file,
                    )

        super().initialize(event_bus=event_bus, db_manager=db_manager)

        if isinstance(self._engine, InventoryEngine):
            if self._parts_engine is None:
                self._parts_engine = self._resolve_parts_engine()
            if self._parts_engine is not None:
                self._engine.set_parts_engine(self._parts_engine)
                reindexed = getattr(self._parts_engine, "catalog_reindexed", None)
                if reindexed is not None and hasattr(reindexed, "connect"):
                    reindexed.connect(self._on_parts_catalog_reindexed)
            else:
                self._engine.refresh_catalog()

    def _on_parts_catalog_reindexed(self, _count: int) -> None:
        if isinstance(self._engine, InventoryEngine):
            self._engine.refresh_catalog()

    def teardown(self) -> None:
        """Disconnect upstream catalog signals and cleanly release resources."""
        if self._parts_engine is not None:
            reindexed = getattr(self._parts_engine, "catalog_reindexed", None)
            if reindexed is not None and hasattr(reindexed, "disconnect"):
                with contextlib.suppress(RuntimeError, TypeError):
                    reindexed.disconnect(self._on_parts_catalog_reindexed)
        self._parts_engine = None
        self._action_export = None
        self._action_reset_filters = None
        self._action_refresh_catalog = None
        super().teardown()
