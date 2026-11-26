"""Microkernel entry point for the Universal Parts Catalog & Blueprint Inspector module."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import PartsManagerView
from slotforge.core.i18n import get_i18n
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.button_bar import make_toolbar_separator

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

    @property
    def dock(self) -> PartsSpecificationsDock | None:
        """Return the Four-Layer Specifications panel instance once initialized."""
        return self._dock

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the Technical Specifications panel for the shell side dock."""
        if self._dock is None:
            return ("", None)
        return ("Technical Specifications", self._dock)

    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card displaying catalog part/brand counts and quick launch."""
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

    def get_menu_items(self) -> dict[str, list[QAction]]:
        """Register the module's side dock toggle action under the ``View`` menu."""
        if self._dock is None:
            return {}
        if self._dock_toggle_action is None:
            self._dock_toggle_action = QAction("Technical Specifications", self._dock)
            self._dock_toggle_action.setCheckable(True)
            self._dock_toggle_action.setProperty("slotforge_dock_toggle", True)
        return {"View": [self._dock_toggle_action]}

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return exclusive view-mode toggles and catalog utility actions for the button bar."""
        if not isinstance(self._view, PartsManagerView):
            return []
        return [
            self._view.action_view_2d,
            self._view.action_view_3d,
            self._view.action_view_split,
            make_toolbar_separator(self._view),
            self._view.action_validate_part,
            self._view.action_reload_catalog,
            self._view.action_export_sheet,
        ]

    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``PartsManagerEngine``."""
        return PartsManagerEngine()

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

    def teardown(self) -> None:
        """Cleanly disconnect signals, release dock reference, and tear down engine/view."""
        if isinstance(self._engine, PartsManagerEngine) and isinstance(
            self._view, PartsManagerView
        ):
            try:
                self._engine.catalog_reindexed.disconnect(self._view.on_catalog_reindexed)
                self._engine.part_selected.disconnect(self._view.display_part)
            except (RuntimeError, TypeError):
                pass
        self._dock_toggle_action = None
        self._dock = None
        super().teardown()
