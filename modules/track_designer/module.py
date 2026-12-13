"""Microkernel entry point for the Track Designer module."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any, override

import shiboken6
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import DEFAULT_GRID_SPACING_MM, TrackDesignerEngine
from modules.track_designer.health import DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG
from modules.track_designer.preferences_widget import TrackDesignerPreferencesWidget
from modules.track_designer.recent_tracks import clear_recent_tracks, get_recent_tracks
from modules.track_designer.view import TrackDesignerView
from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.button_bar import make_toolbar_separator

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


def _count_saved_tracks() -> int:
    """Return the number of saved ``.json`` track documents in ``paths.get_tracks_dir()``."""
    return sum(1 for p in paths.get_tracks_dir().glob("*.json") if p.is_file())


class TrackDesignerSummaryCard(QWidget):
    """Dashboard summary card contributed by the Track Designer module."""

    def __init__(
        self,
        saved_count: int | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TrackDesignerSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title_label = QLabel("Track Designer", self)
        self.title_label.setProperty("role", "card_title")
        layout.addWidget(self.title_label)

        initial_count = _count_saved_tracks() if saved_count is None else saved_count
        self.count_label = QLabel(self._format_count(initial_count), self)
        self.count_label.setObjectName("lbl_track_designer_saved_count")
        self.count_label.setProperty("role", "metric_value")
        layout.addWidget(self.count_label)

        self.subtitle_label = QLabel("2D CAD slot car circuit layout planner", self)
        self.subtitle_label.setProperty("role", "muted")
        layout.addWidget(self.subtitle_label)

        layout.addStretch(1)

        self.launch_button = QPushButton("Open Track Designer", self)
        self.launch_button.setObjectName("btn_open_track_designer")
        self.launch_button.setProperty("role", "quick_launch")
        self.launch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.launch_button.clicked.connect(
            lambda: self._event_bus.active_module_changed.emit("track_designer")
        )
        layout.addWidget(self.launch_button)

        self._event_bus.track_saved.connect(self._on_tracks_changed)
        self._event_bus.document_state_changed.connect(self._on_tracks_changed)

    @staticmethod
    def _format_count(count: int) -> str:
        noun = "track" if count == 1 else "tracks"
        return f"{count} saved {noun}"

    def _on_tracks_changed(self, *_args: object) -> None:
        self.refresh_count()

    def refresh_count(self) -> int:
        """Re-scan the tracks directory and update the displayed saved track count."""
        count = _count_saved_tracks()
        if shiboken6.isValid(self) and shiboken6.isValid(self.count_label):
            self.count_label.setText(self._format_count(count))
        return count


class TrackDesignerModule(BaseModule):
    """Interactive 2D CAD slot car circuit layout planner module."""

    def __init__(self, metadata) -> None:
        super().__init__(metadata)
        self._recent_tracks_menu: QMenu | None = None
        self._action_open_tracks_folder: QAction | None = None
        self._sep_after_recent: QAction | None = None
        self._sep_after_save: QAction | None = None

    @property
    def properties_widget(self) -> TrackPropertiesDock | None:
        """Return the ``TrackPropertiesDock`` panel once initialized."""
        if isinstance(self._view, TrackDesignerView) and shiboken6.isValid(
            self._view.properties_widget
        ):
            return self._view.properties_widget
        return None

    @override
    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``TrackDesignerEngine``."""
        return TrackDesignerEngine()

    @override
    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate ``TrackDesignerView`` bound to ``engine``."""
        if not isinstance(engine, TrackDesignerEngine):
            msg = f"Expected TrackDesignerEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return TrackDesignerView(engine=engine, event_bus=self._event_bus)

    def _resolve_parts_engine(self) -> Any:
        """Dynamically look up the ``parts_manager`` engine via ``ModuleManager``."""
        if self._module_manager is None:
            return None
        getter = getattr(self._module_manager, "get_module", None)
        if not callable(getter):
            return None
        parts_mod = getter("parts_manager")
        if parts_mod is None or not hasattr(parts_mod, "get_engine"):
            return None
        return parts_mod.get_engine()

    @override
    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Register i18n strings, initialize engine/view, and bind ``parts_manager``."""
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
        event_bus.preferences_updated.connect(self._on_preferences_updated)

        parts_engine = self._resolve_parts_engine()
        if parts_engine is not None and isinstance(self._engine, TrackDesignerEngine):
            self._engine.set_parts_engine(parts_engine)
            if isinstance(self._view, TrackDesignerView):
                if hasattr(parts_engine, "catalog_reindexed"):
                    parts_engine.catalog_reindexed.connect(
                        self._view.palette_widget.refresh_catalog
                    )
                self._view.palette_widget.refresh_catalog()

    @override
    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the ``TrackPropertiesDock`` for the shell's right-hand Properties dock."""
        panel = self.properties_widget
        if panel is None:
            return ("", None)
        return ("Track Properties", panel)

    def get_ribbon_groups(self) -> list[dict[str, object]]:
        """Return structured View and Edit ribbon action groups."""
        if not isinstance(self._view, TrackDesignerView):
            return []
        return [
            {
                "title": "Tools",
                "actions": [
                    self._view.action_select_tool,
                    self._view.action_measure_tool,
                ],
            },
            {
                "title": "View",
                "actions": [
                    self._view.action_grid,
                    self._view.action_snap,
                    self._view.action_power_overlay,
                    self._view.action_center,
                    self._view.action_zoom_fit,
                ],
            },
            {
                "title": "Edit",
                "actions": [
                    self._view.action_flip,
                    self._view.action_toggle_head,
                    self._view.action_delete,
                ],
            },
        ]

    @override
    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return ordered toolbar actions with Spaces-parity icons and Space selector."""
        if not isinstance(self._view, TrackDesignerView):
            return []
        selector = self._view.ensure_space_selector()
        selector.refresh_spaces()
        return [
            self._view.action_select_tool,
            self._view.action_measure_tool,
            make_toolbar_separator(self._view),
            self._view.action_grid,
            self._view.action_snap,
            self._view.action_power_overlay,
            make_toolbar_separator(self._view),
            self._view.action_zoom_fit,
            self._view.action_center,
            make_toolbar_separator(self._view),
            self._view.action_flip,
            self._view.action_toggle_head,
            self._view.action_delete,
            make_toolbar_separator(self._view),
            selector,
        ]

    def open_tracks_folder(self) -> None:
        """Open ``~/.moduslot/documents/tracks/`` in the system file manager."""
        tracks_dir = paths.get_tracks_dir()
        url = QUrl.fromLocalFile(str(tracks_dir.resolve()))
        event_bus = self._event_bus if self._event_bus is not None else get_event_bus()
        success = QDesktopServices.openUrl(url)
        if success:
            event_bus.toast_requested.emit(
                "Track Designer",
                f"Opened tracks folder: {tracks_dir}",
                "info",
            )
        else:
            event_bus.toast_requested.emit(
                "File System Error",
                f"Failed to open folder: {tracks_dir}",
                "error",
            )

    def open_recent_track(self, file_path: Path | str) -> bool:
        """Open a track layout from the recent tracks submenu with dirty-state guard."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.open_recent_track(file_path)
        return False

    def clear_recent_tracks(self) -> None:
        """Clear all recent track entries and immediately refresh the submenu."""
        clear_recent_tracks()
        self._rebuild_recent_tracks_menu()

    def _rebuild_recent_tracks_menu(self) -> None:
        """Dynamically populate the ``Open Recent`` submenu from persisted MRU history."""
        if self._recent_tracks_menu is None or not shiboken6.isValid(self._recent_tracks_menu):
            return
        menu = self._recent_tracks_menu
        menu.clear()

        i18n = get_i18n()
        recent_files = get_recent_tracks()
        if not recent_files:
            placeholder = QAction(
                i18n.tr("track_designer.menu.no_recent_tracks", default="No Recent Tracks"),
                menu,
            )
            placeholder.setEnabled(False)
            menu.addAction(placeholder)
            return

        for idx, track_path in enumerate(recent_files, 1):
            label = f"&{idx}. {track_path.name}"
            act = QAction(label, menu)
            act.setToolTip(str(track_path))
            act.setStatusTip(str(track_path))
            act.triggered.connect(lambda _checked=False, p=track_path: self.open_recent_track(p))
            menu.addAction(act)

        menu.addSeparator()
        clear_act = QAction(
            i18n.tr("track_designer.menu.clear_recent_tracks", default="Clear Recent Tracks"),
            menu,
        )
        clear_act.triggered.connect(self.clear_recent_tracks)
        menu.addAction(clear_act)

    def _ensure_file_menu_extras(
        self,
        view: TrackDesignerView,
    ) -> tuple[QMenu, QAction, QAction, QAction]:
        i18n = get_i18n()

        recent_label = i18n.tr("track_designer.menu.open_recent", default="Open Recent")
        if self._recent_tracks_menu is None or not shiboken6.isValid(self._recent_tracks_menu):
            recent_menu = QMenu(recent_label, view)
            recent_menu.menuAction().setProperty("sf_icon_name", "file_open")
            recent_menu.aboutToShow.connect(self._rebuild_recent_tracks_menu)
            self._recent_tracks_menu = recent_menu
        else:
            self._recent_tracks_menu.setTitle(recent_label)
        self._rebuild_recent_tracks_menu()

        label = i18n.tr("menu.open_tracks_folder", default="Open Tracks Folder")
        tip = i18n.tr(
            "menu.open_tracks_folder_tip",
            default="Open the default tracks document directory in your system file manager",
        )
        if self._action_open_tracks_folder is None or not shiboken6.isValid(
            self._action_open_tracks_folder
        ):
            action = QAction(label, view)
            action.setStatusTip(tip)
            action.setToolTip(tip)
            action.setProperty("sf_icon_name", "file_open")
            action.triggered.connect(self.open_tracks_folder)
            self._action_open_tracks_folder = action
        else:
            self._action_open_tracks_folder.setText(label)
            self._action_open_tracks_folder.setStatusTip(tip)
            self._action_open_tracks_folder.setToolTip(tip)

        if self._sep_after_recent is None or not shiboken6.isValid(self._sep_after_recent):
            sep_recent = QAction(view)
            sep_recent.setSeparator(True)
            self._sep_after_recent = sep_recent

        if self._sep_after_save is None or not shiboken6.isValid(self._sep_after_save):
            sep_save = QAction(view)
            sep_save.setSeparator(True)
            self._sep_after_save = sep_save

        return (
            self._recent_tracks_menu,
            self._sep_after_recent,
            self._sep_after_save,
            self._action_open_tracks_folder,
        )

    @override
    def get_menu_items(self) -> dict[str, list[QAction]]:
        """Return File, Edit, and View menu actions contributed when Track Designer is active."""
        if not isinstance(self._view, TrackDesignerView):
            return {}
        recent_menu, sep_after_recent, sep_after_save, open_folder_action = (
            self._ensure_file_menu_extras(self._view)
        )
        return {
            "File": [
                self._view.action_new_track,
                self._view.action_open_track,
                recent_menu.menuAction(),
                sep_after_recent,
                self._view.action_save_track,
                self._view.action_save_track_as,
                sep_after_save,
                open_folder_action,
            ],
            "Edit": [
                self._view.action_undo,
                self._view.action_redo,
                self._view.action_copy,
                self._view.action_paste,
                self._view.action_flip,
                self._view.action_delete,
            ],
            "View": [
                self._view.action_grid,
                self._view.action_snap,
                self._view.action_zoom_fit,
                self._view.action_toggle_palette,
                self._view.action_toggle_properties,
            ],
        }

    @override
    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Delegate to ``get_menu_items()`` for shell menu injection."""
        return self.get_menu_items()

    @override
    def get_document_name(self) -> str | None:
        """Return the active track document filename for the shell window title."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.get_document_name()
        return None

    @override
    def is_dirty(self) -> bool:
        """Return True when the active track circuit has unsaved changes."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.is_dirty()
        return False

    def prompt_save_dialog(self) -> bool:
        """Prompt user to save/discard/cancel unsaved track changes."""
        if isinstance(self._view, TrackDesignerView):
            return self._view.prompt_save_dialog()
        return True

    def receive_handoff(self, payload: dict[str, Any]) -> bool:
        """Load a hand-off track document and space underlay emitted by another module."""
        if not isinstance(self._view, TrackDesignerView) or not isinstance(payload, dict):
            return False

        def _apply_handoff_metadata() -> None:
            if not isinstance(self._engine, TrackDesignerEngine):
                return
            meta = payload.get("metadata")
            track_set = payload.get("track_set")
            ts_meta = track_set.get("metadata") if isinstance(track_set, dict) else None
            raw_mode = (
                payload.get("track_mode")
                or (meta.get("track_mode") if isinstance(meta, dict) else None)
                or (ts_meta.get("track_mode") if isinstance(ts_meta, dict) else None)
            )
            raw_flow = (
                payload.get("flow_direction")
                or (meta.get("flow_direction") if isinstance(meta, dict) else None)
                or (ts_meta.get("flow_direction") if isinstance(ts_meta, dict) else None)
            )
            if isinstance(raw_mode, str) and raw_mode.strip():
                self._engine.set_track_mode(raw_mode)
            if isinstance(raw_flow, str) and raw_flow.strip():
                self._engine.set_flow_direction(raw_flow)
            self._engine.evaluate_flow_direction()
            self._engine.evaluate_track_mode()
            self._view.flush_circuit_analysis()

        track_path_raw = payload.get("track_path")
        if isinstance(track_path_raw, str) and track_path_raw.strip():
            path = Path(track_path_raw)
            if path.is_file():
                loaded = self._view.load_document(path)
                if loaded:
                    _apply_handoff_metadata()
                    self._view.canvas.zoom_to_fit()
                return loaded
        space_path_raw = payload.get("space_underlay_path")
        if isinstance(space_path_raw, str) and space_path_raw.strip():
            space_path = Path(space_path_raw)
            if space_path.is_file():
                self._view.canvas.set_space_underlay(space_path)
                if isinstance(self._engine, TrackDesignerEngine):
                    self._engine.set_space_underlay_path(space_path)
        _apply_handoff_metadata()
        self._view.canvas.zoom_to_fit()
        return True

    @override
    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary card displaying saved track count and quick launch."""
        if not self.is_dashboard_widget_visible():
            return None
        saved_count = (
            len(self._engine.list_saved_tracks())
            if isinstance(self._engine, TrackDesignerEngine)
            else _count_saved_tracks()
        )
        return TrackDesignerSummaryCard(saved_count=saved_count, event_bus=self._event_bus)

    def _on_preferences_updated(self, _config: dict[str, object]) -> None:
        """Reactively recalculate circuit health when preferences change."""
        if isinstance(self._engine, TrackDesignerEngine):
            self._engine.reload_tolerance_settings()
        if isinstance(self._view, TrackDesignerView):
            self._view.flush_circuit_analysis()

    @override
    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget | None:
        """Return a fresh ``TrackDesignerPreferencesWidget`` for ``PreferencesDialog``."""
        engine = self._engine if isinstance(self._engine, TrackDesignerEngine) else None
        return TrackDesignerPreferencesWidget(
            engine=engine,
            config_manager=config_manager,
            event_bus=self._event_bus,
            parent=parent,
        )

    @override
    def get_default_config(self) -> dict[str, Any]:
        """Return default configuration values for ``track_designer``."""
        return {
            "grid_spacing_mm": DEFAULT_GRID_SPACING_MM,
            "snap_enabled": True,
            **DEFAULT_TRACK_DESIGNER_TOLERANCE_CONFIG,
        }

    @override
    def teardown(self) -> None:
        """Release cached menu actions, clear active track bindings, and tear down resources."""
        from moduslot.core.io_discovery import get_io_registry

        get_io_registry().clear_active_track_bindings()
        if self._event_bus is not None:
            with contextlib.suppress(RuntimeError, TypeError):
                self._event_bus.preferences_updated.disconnect(self._on_preferences_updated)
        self._recent_tracks_menu = None
        self._action_open_tracks_folder = None
        self._sep_after_recent = None
        self._sep_after_save = None
        super().teardown()
