"""Microkernel entry point for the Track Sketcher module."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from modules.sketcher.dock import SketcherPropertiesDock
from modules.sketcher.engine import SketcherEngine
from modules.sketcher.view import SketcherView
from slotforge.core import paths
from slotforge.core.i18n import get_i18n
from slotforge.modules.base import BaseEngine, BaseModule, BaseView
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus, get_event_bus
from slotforge.ui.button_bar import make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class SketcherSummaryCard(QWidget):
    """Dashboard summary card contributed by the Track Sketcher module."""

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

        title = QLabel("Track Sketcher", self)
        title.setProperty("role", "card_title")
        layout.addWidget(title)

        subtitle = QLabel("Draft or import raster track diagrams into CAD layouts", self)
        subtitle.setProperty("role", "muted")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        layout.addStretch(1)

        self.launch_button = QPushButton("Open Track Sketcher", self)
        self.launch_button.setObjectName("btn_open_sketcher")
        self.launch_button.setProperty("role", "quick_launch")
        self.launch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.launch_button.clicked.connect(
            lambda: self._event_bus.active_module_changed.emit("sketcher")
        )
        layout.addWidget(self.launch_button)


class SketcherModule(BaseModule):
    """Interactive Track Sketcher & raster-to-CAD conversion module."""

    @property
    def properties_widget(self) -> SketcherPropertiesDock | None:
        """Return the ``SketcherPropertiesDock`` panel once initialized."""
        if isinstance(self._view, SketcherView) and shiboken6.isValid(self._view.properties_dock):
            return self._view.properties_dock
        return None

    @override
    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``SketcherEngine``."""
        return SketcherEngine()

    @override
    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate ``SketcherView`` bound to ``engine``."""
        if not isinstance(engine, SketcherEngine):
            msg = f"Expected SketcherEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return SketcherView(engine=engine, event_bus=self._event_bus)

    def _get_other_module(self, module_id: str) -> Any:
        if self._module_manager is None:
            return None
        getter = getattr(self._module_manager, "get_module", None)
        if not callable(getter):
            return None
        return getter(module_id)

    @override
    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register i18n, wire ``parts_manager``, check optional ``spaces``, and connect export."""
        i18n = get_i18n()
        if _I18N_DIR.is_dir():
            for lang_file in sorted(_I18N_DIR.glob("*.json")):
                if lang_file.is_file():
                    i18n.register_module_dictionary(
                        self.metadata.id,
                        lang_file.stem,
                        lang_file,
                    )

        super().initialize(event_bus, db_manager)

        # Hard dependency: bind parts_manager engine
        parts_mod = self._get_other_module("parts_manager")
        if parts_mod is not None and hasattr(parts_mod, "get_engine"):
            parts_engine = parts_mod.get_engine()
            if parts_engine is not None and isinstance(self._engine, SketcherEngine):
                self._engine.set_parts_engine(parts_engine)

        # Soft dependency: check spaces module availability
        spaces_mod = self._get_other_module("spaces")
        if isinstance(self._view, SketcherView):
            self._view.set_spaces_enabled(spaces_mod is not None or self._module_manager is None)
            self._view.refresh_catalog_selectors()
            self._view.open_in_designer_requested.connect(self.open_in_track_designer)
            event_bus.space_saved.connect(lambda _p: self._view.refresh_spaces_selector())

    def open_in_track_designer(
        self,
        output_path: Path | None = None,
        layout_name: str = "Sketched Track Layout",
    ) -> Path | None:
        """Serialize fitted layout to ``TrackSet`` JSON and switch to ``track_designer``."""
        if not isinstance(self._engine, SketcherEngine):
            return None

        if isinstance(self._view, SketcherView) and self._engine.last_result is None:
            self._view.regenerate_track()

        payload = self._engine.build_track_set_payload(name=layout_name)
        event_bus = self._event_bus if self._event_bus is not None else get_event_bus()
        if payload is None:
            event_bus.toast_requested.emit(
                "Track Sketcher",
                "Draw or import a track sketch before exporting to Track Designer.",
                "warning",
            )
            return None

        target_path = (
            output_path
            if output_path is not None
            else paths.get_tracks_dir() / "sketched_track.json"
        )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

        # Load into TrackDesignerView if available
        td_mod = self._get_other_module("track_designer")
        if td_mod is not None and hasattr(td_mod, "get_view"):
            td_view = td_mod.get_view()
            if td_view is not None and hasattr(td_view, "load_document"):
                td_view.load_document(target_path)

        self._engine.set_dirty(False)
        event_bus.active_module_changed.emit("track_designer")
        event_bus.toast_requested.emit(
            "Track Sketcher",
            f"Exported {len(payload['pieces'])} pieces to Track Designer.",
            "info",
        )
        return target_path

    @override
    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the ``SketcherPropertiesDock`` for the shell's right-hand Properties dock."""
        panel = self.properties_widget
        if panel is None:
            return ("", None)
        return ("Sketcher Metrics", panel)

    def get_ribbon_groups(self) -> list[dict[str, object]]:
        """Return structured Ribbon groups for Track System, Drafting, Image, and Solve."""
        if not isinstance(self._view, SketcherView):
            return []
        return [
            {
                "title": "Track System",
                "actions": [
                    self._view.brand_combo,
                    self._view.system_combo,
                    self._view.space_combo,
                ],
            },
            {
                "title": "Drafting Tools",
                "actions": [
                    self._view.action_freehand,
                    self._view.action_spline,
                    self._view.action_polyline,
                    self._view.action_clear_sketch,
                ],
            },
            {
                "title": "Reference Image",
                "actions": [
                    self._view.action_import_image,
                    self._view.action_onion_skin,
                    self._view.opacity_widget,
                    self._view.action_calibrate_scale,
                ],
            },
            {
                "title": "Solve & Export",
                "actions": [
                    self._view.action_regenerate,
                    self._view.auto_regenerate_checkbox,
                    self._view.action_open_in_designer,
                ],
            },
        ]

    @override
    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return ordered toolbar actions and widgets for the top button bar."""
        if not isinstance(self._view, SketcherView):
            return []
        self._view.refresh_spaces_selector()
        return [
            self._view.brand_combo,
            self._view.system_combo,
            self._view.space_combo,
            make_toolbar_separator(self._view),
            self._view.action_freehand,
            self._view.action_spline,
            self._view.action_polyline,
            self._view.action_clear_sketch,
            make_toolbar_separator(self._view),
            self._view.action_import_image,
            self._view.action_onion_skin,
            self._view.opacity_widget,
            self._view.action_calibrate_scale,
            make_toolbar_separator(self._view),
            self._view.action_regenerate,
            self._view.auto_regenerate_checkbox,
            self._view.action_open_in_designer,
        ]

    @override
    def get_dashboard_widget(self) -> QWidget | None:
        """Return a fresh Dashboard summary card for Track Sketcher."""
        return SketcherSummaryCard(event_bus=self._event_bus)
