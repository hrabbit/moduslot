"""Microkernel entry point for the Universal Parts Catalog & Blueprint Inspector module."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from modules.parts_manager.dock import PartsSpecificationsDock
from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.view import PartsManagerView
from slotforge.core.i18n import get_i18n
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.ui.button_bar import make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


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
