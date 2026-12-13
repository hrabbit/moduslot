"""Microkernel entry point for the Universal Parts Catalog & Blueprint Inspector module."""

from __future__ import annotations

import contextlib
from pathlib import Path

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import (
    VIEW_MODE_2D,
    VIEW_MODE_3D,
    VIEW_MODE_SPLIT,
    PartsManagerView,
)
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.button_bar import SFSegmentedButtonGroup
from moduslot.ui.preferences.dashboard_section import ModuleDashboardPreferencesWidget

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class PartsCatalogSummaryCard(QWidget):
    """Dashboard summary card contributed by the Parts Manager module."""

    def __init__(
        self,
        total_parts: int,
        brand_count: int,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PartsCatalogSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title_label = QLabel("Parts Catalog", self)
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        self.parts_count_label = QLabel(f"{total_parts} catalog parts", self)
        self.parts_count_label.setObjectName("lbl_parts_catalog_count")
        self.parts_count_label.setProperty("role", "metric_value")
        layout.addWidget(self.parts_count_label)

        brand_word = "brand" if brand_count == 1 else "brands"
        self.brands_count_label = QLabel(f"{brand_count} {brand_word} indexed", self)
        self.brands_count_label.setObjectName("lbl_parts_brands_count")
        self.brands_count_label.setProperty("role", "muted")
        layout.addWidget(self.brands_count_label)

        layout.addStretch(1)

        self.browse_button = QPushButton("Browse Parts Catalog", self)
        self.browse_button.setObjectName("btn_browse_parts_catalog")
        self.browse_button.setProperty("role", "quick_launch")
        self.browse_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_button.clicked.connect(self._on_browse_clicked)
        layout.addWidget(self.browse_button)

    def _on_browse_clicked(self) -> None:
        self._event_bus.active_module_changed.emit("parts_manager")


class PartsManagerModule(BaseModule):
    """Universal Parts Catalog, 2D/3D Technical Blueprint Inspector, and geometry provider."""

    def __init__(self, metadata) -> None:
        super().__init__(metadata)
        self._dock: PartsSpecificationsDock | None = None
        self._dock_toggle_action: QAction | None = None
        self._view_mode_group: SFSegmentedButtonGroup | None = None

    @property
    def dock(self) -> PartsSpecificationsDock | None:
        """Return the Four-Layer Specifications panel instance once initialized."""
        return self._dock

    @property
    def view_mode_group(self) -> SFSegmentedButtonGroup | None:
        """Return the unified segmented toolbar button group for 2D/3D/Split view switching."""
        return self._view_mode_group

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the Technical Specifications panel for the shell side dock."""
        if self._dock is None:
            return ("", None)
        return ("Technical Specifications", self._dock)

    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card displaying catalog part/brand counts and quick launch."""
        if not self.is_dashboard_widget_visible():
            return None
        total_parts = 0
        brand_count = 0
        if isinstance(self._engine, PartsManagerEngine):
            total_parts = len(self._engine.get_catalog())
            facets = self._engine.get_index_facets()
            brand_count = len(facets.get("brands", []))
        return PartsCatalogSummaryCard(
            total_parts=total_parts,
            brand_count=brand_count,
            event_bus=self._event_bus,
        )

    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget:
        """Return the Parts Manager Preferences page with Dashboard Widget visibility."""
        return ModuleDashboardPreferencesWidget(
            self.get_id(),
            config_manager=config_manager,
            event_bus=self._event_bus,
            parent=parent,
        )

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Contribute module actions to the host ``File``, ``Tools``, and ``View`` menus."""
        menus: dict[str, list[QAction]] = {}
        if isinstance(self._view, PartsManagerView):
            menus["File"] = [
                self._view.action_reload_catalog,
                self._view.action_open_user_catalog,
                self._view.action_export_part,
                self._view.action_export_pdf,
            ]
            menus["Tools"] = [
                self._view.action_validate_part,
            ]
        if self._dock is not None:
            if self._dock_toggle_action is None:
                self._dock_toggle_action = QAction("Technical Specifications", self._dock)
                self._dock_toggle_action.setCheckable(True)
                self._dock_toggle_action.setProperty("moduslot_dock_toggle", True)
            menus["View"] = [self._dock_toggle_action]
        return menus

    def get_menu_items(self) -> dict[str, list[QAction]]:
        """Backward-compatible alias for ``get_menu_actions()``."""
        return self.get_menu_actions()

    def _ensure_view_mode_group(self, view: PartsManagerView) -> SFSegmentedButtonGroup:
        """Create and wire the mutually exclusive segmented button group for view modes."""
        if self._view_mode_group is not None and shiboken6.isValid(self._view_mode_group):
            self._view_mode_group.set_current_key(view.view_mode)
            return self._view_mode_group

        group = SFSegmentedButtonGroup()
        group.add_segment(
            VIEW_MODE_2D,
            "2D Schematic",
            icon_name="view_2d",
            tooltip="Switch to 2D Blueprint Schematic View",
            checked=view.view_mode == VIEW_MODE_2D,
        )
        group.add_segment(
            VIEW_MODE_3D,
            "3D Isometric",
            icon_name="view_3d",
            tooltip="Switch to 3D Isometric View",
            checked=view.view_mode == VIEW_MODE_3D,
        )
        group.add_segment(
            VIEW_MODE_SPLIT,
            "Split View",
            icon_name="view_split",
            tooltip="Switch to Side-by-Side 2D & 3D Split View",
            checked=view.view_mode == VIEW_MODE_SPLIT,
        )
        group.selection_changed.connect(view.set_view_mode)
        view.view_mode_changed.connect(group.set_current_key)
        self._view_mode_group = group
        return group

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return the segmented view-mode group for the top button bar."""
        if not isinstance(self._view, PartsManagerView):
            return []
        view_mode_group = self._ensure_view_mode_group(self._view)
        return [view_mode_group]

    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``PartsManagerEngine``."""
        return PartsManagerEngine(event_bus=self._event_bus)

    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate ``PartsManagerView`` and its ``PartsSpecificationsDock``."""
        if not isinstance(engine, PartsManagerEngine):
            msg = f"Expected PartsManagerEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        self._dock = PartsSpecificationsDock()
        return PartsManagerView(
            engine=engine,
            dock=self._dock,
            event_bus=self._event_bus,
        )

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register i18n, wire engine signals to view/dock, and index the catalog."""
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

        if isinstance(self._engine, PartsManagerEngine) and isinstance(
            self._view, PartsManagerView
        ):
            self._engine.catalog_reindexed.connect(self._view.on_catalog_reindexed)
            self._engine.part_selected.connect(self._view.display_part)
            self._engine.reload_catalog()

        event_bus.inspect_part_requested.connect(self._on_inspect_part_requested)

    def _on_inspect_part_requested(self, part_number: str, system_id: str) -> None:
        """Switch to Parts Manager and select the requested part in the catalog."""
        main_window = getattr(self, "_main_window", None)
        if main_window is None:
            ctx = getattr(self, "context", None)
            app = getattr(ctx, "app", None) if ctx is not None else None
            main_window = getattr(app, "main_window", None) if app is not None else None

        if main_window is not None and hasattr(main_window, "set_active_module"):
            main_window.set_active_module("parts_manager")
        elif self._event_bus is not None:
            self._event_bus.active_module_changed.emit("parts_manager")

        if isinstance(self._view, PartsManagerView) and shiboken6.isValid(self._view):
            self._view.select_part_by_sku(part_number, system_id or None)

    def teardown(self) -> None:
        """Cleanly disconnect signals, release dock reference, and tear down engine/view."""
        if self._event_bus is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._event_bus.inspect_part_requested.disconnect(self._on_inspect_part_requested)
        if isinstance(self._engine, PartsManagerEngine) and isinstance(
            self._view, PartsManagerView
        ):
            try:
                self._engine.catalog_reindexed.disconnect(self._view.on_catalog_reindexed)
                self._engine.part_selected.disconnect(self._view.display_part)
            except (RuntimeError, TypeError):
                pass
        if isinstance(self._view, PartsManagerView) and self._view_mode_group is not None:
            try:
                self._view_mode_group.selection_changed.disconnect(self._view.set_view_mode)
                self._view.view_mode_changed.disconnect(self._view_mode_group.set_current_key)
            except (RuntimeError, TypeError):
                pass
            if shiboken6.isValid(self._view_mode_group) and self._view_mode_group.parent() is None:
                self._view_mode_group.deleteLater()
        self._view_mode_group = None
        self._dock_toggle_action = None
        self._dock = None
        super().teardown()
