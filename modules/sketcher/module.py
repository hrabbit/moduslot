"""Microkernel entry point for the Sketcher module."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QVBoxLayout, QWidget, QWidgetAction

from modules.sketcher.engine import SketcherEngine
from modules.sketcher.preferences_widget import DEFAULT_SKETCHER_CONFIG, SketcherPreferencesWidget
from modules.sketcher.view import SketcherView
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView
from moduslot.modules.loader import get_module_manager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.button_bar import make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class SketcherSummaryCard(QWidget):
    """Dashboard quick-launch summary card contributed by the Sketcher module."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SketcherSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel("Sketcher", self)
        title.setProperty("role", "card_title")
        layout.addWidget(title)

        subtitle = QLabel("Freehand circuit sketching & modular track generation", self)
        subtitle.setProperty("role", "muted")
        layout.addWidget(subtitle)
        layout.addStretch(1)

        btn = QPushButton("Open Sketcher", self)
        btn.setObjectName("btn_open_sketcher")
        btn.setProperty("role", "quick_launch")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda: self._event_bus.active_module_changed.emit("sketcher"))
        layout.addWidget(btn)


class SketcherModule(BaseModule):
    """Space-constrained freehand circuit sketcher and modular track generator."""

    def __init__(self, metadata: Any) -> None:
        super().__init__(metadata)
        self._recent_menu: QMenu | None = None
        self._toolbar_cache: list[QAction] = []

    @override
    def create_engine(self) -> BaseEngine:
        return SketcherEngine()

    @override
    def create_view(self, engine: BaseEngine) -> BaseView:
        assert isinstance(engine, SketcherEngine)
        return SketcherView(engine=engine, event_bus=self._event_bus)

    @override
    def initialize(
        self,
        event_bus: EventBus | None = None,
        db_manager: DatabaseManager | None = None,
        parts_engine: Any = None,
    ) -> None:
        super().initialize(event_bus=event_bus, db_manager=db_manager)
        if _I18N_DIR.is_dir():
            i18n = get_i18n()
            for lang_file in _I18N_DIR.glob("*.json"):
                with contextlib.suppress(OSError, ValueError):
                    data = json.loads(lang_file.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        i18n.register_module_dictionary("sketcher", lang_file.stem, data)

        resolved_parts = parts_engine
        if resolved_parts is None:
            pm = get_module_manager().get_module("parts_manager")
            if pm is not None:
                resolved_parts = pm.get_engine()

        if isinstance(self._engine, SketcherEngine) and resolved_parts is not None:
            self._engine.set_parts_engine(resolved_parts)
        if isinstance(self._view, SketcherView):
            self._view.refresh_catalog_selectors()
            self._view.refresh_spaces_selector()

    @override
    def get_toolbar_actions(self) -> list[QAction]:
        if not isinstance(self._view, SketcherView):
            return []
        if self._toolbar_cache and all(shiboken6.isValid(a) for a in self._toolbar_cache):
            return list(self._toolbar_cache)

        tb = self._view.toolbar
        brand_act = QWidgetAction(self._view)
        brand_act.setDefaultWidget(tb.brand_combo)

        sys_act = QWidgetAction(self._view)
        sys_act.setDefaultWidget(tb.system_combo)

        space_act = QWidgetAction(self._view)
        space_act.setDefaultWidget(tb.space_combo)

        vp_act = QWidgetAction(self._view)
        vp_act.setDefaultWidget(tb.viewport_group_widget)

        self._toolbar_cache = [
            brand_act,
            sys_act,
            space_act,
            make_toolbar_separator(self._view),
            tb.action_pen,
            tb.action_eraser,
            tb.action_pan,
            make_toolbar_separator(self._view),
            tb.action_check_radii,
            make_toolbar_separator(self._view),
            tb.action_grid,
            vp_act,
            make_toolbar_separator(self._view),
            tb.action_clear_lines,
            tb.action_clear_track,
        ]
        return list(self._toolbar_cache)

    def _rebuild_recent_menu(self) -> None:
        if self._recent_menu is None or not isinstance(self._view, SketcherView):
            return
        self._recent_menu.clear()
        recents = self._view.sketcher_engine.recent_manager.get_recent()
        if not recents:
            placeholder = QAction("No Recent Sketches", self._recent_menu)
            placeholder.setEnabled(False)
            self._recent_menu.addAction(placeholder)
            return
        for idx, path in enumerate(recents, start=1):
            act = QAction(f"&{idx}. {path.name}", self._recent_menu)
            act.setToolTip(str(path))
            act.triggered.connect(lambda _checked=False, p=path: self._view.open_sketch_file(p))
            self._recent_menu.addAction(act)
        self._recent_menu.addSeparator()
        clear_act = QAction("Clear Recent Sketches", self._recent_menu)
        clear_act.triggered.connect(self._view.sketcher_engine.recent_manager.clear_recent)
        self._recent_menu.addAction(clear_act)

    @override
    def get_menu_items(self) -> dict[str, list[QAction]]:
        if not isinstance(self._view, SketcherView):
            return {}
        if self._recent_menu is None or not shiboken6.isValid(self._recent_menu):
            self._recent_menu = QMenu("Open Recent", self._view)
            self._recent_menu.aboutToShow.connect(self._rebuild_recent_menu)
        self._rebuild_recent_menu()
        tb = self._view.toolbar
        return {
            "File": [
                tb.action_new_sketch,
                tb.action_open_sketch,
                self._recent_menu.menuAction(),
                tb.action_save_sketch,
                tb.action_save_sketch_as,
            ]
        }

    @override
    def get_menu_actions(self) -> dict[str, list[QAction]]:
        return self.get_menu_items()

    @override
    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return ``(panel_title, panel_widget)`` for the shell's shared right-hand dock."""
        if isinstance(self._view, SketcherView) and shiboken6.isValid(self._view.properties_dock):
            return ("Track Generator", self._view.properties_dock)
        return ("", None)

    @override
    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget | None:
        return SketcherPreferencesWidget(
            config_manager=config_manager,
            event_bus=self._event_bus,
            parent=parent,
        )

    @override
    def get_default_config(self) -> dict[str, Any]:
        return dict(DEFAULT_SKETCHER_CONFIG)

    @override
    def get_dashboard_widget(self) -> QWidget | None:
        if not self.is_dashboard_widget_visible():
            return None
        return SketcherSummaryCard(event_bus=self._event_bus)

    @override
    def get_document_name(self) -> str | None:
        if isinstance(self._view, SketcherView):
            return self._view.get_document_name()
        return None

    @override
    def is_dirty(self) -> bool:
        if isinstance(self._view, SketcherView):
            return self._view.is_dirty()
        return False

    @override
    def teardown(self) -> None:
        if isinstance(self._view, SketcherView):
            with contextlib.suppress(RuntimeError):
                self._view.wait_for_worker(2000)
        self._toolbar_cache.clear()
        self._recent_menu = None
        super().teardown()
