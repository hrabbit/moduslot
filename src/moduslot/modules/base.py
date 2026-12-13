"""Abstract microkernel contracts and base classes for ModuSlot modules."""

from __future__ import annotations

import sqlite3
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDockWidget, QWidget

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.help import HelpTopic
from moduslot.core.resolver import normalize_dependency_map
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus

DASHBOARD_WIDGET_VISIBLE_KEY = "show_dashboard_widget"


def get_dashboard_widget_visible(
    module_id: str,
    config_manager: ConfigManager | None = None,
) -> bool:
    """Return whether ``module_id`` should display its summary card on the Dashboard."""
    cfg = config_manager if config_manager is not None else get_config_manager()
    get_section = getattr(cfg, "get_section", None)
    if callable(get_section):
        section = get_section(module_id)
        if isinstance(section, dict) and DASHBOARD_WIDGET_VISIBLE_KEY in section:
            return bool(section[DASHBOARD_WIDGET_VISIBLE_KEY])

    dotted_key = f"{module_id}.{DASHBOARD_WIDGET_VISIBLE_KEY}"
    get_fn = getattr(cfg, "get", None)
    if callable(get_fn):
        dotted_val = get_fn("modules", dotted_key, None)
        if dotted_val is not None:
            return bool(dotted_val)
        nested = get_fn("modules", module_id, None)
        if isinstance(nested, dict) and DASHBOARD_WIDGET_VISIBLE_KEY in nested:
            return bool(nested[DASHBOARD_WIDGET_VISIBLE_KEY])
    return True


def set_dashboard_widget_visible(
    module_id: str,
    visible: bool,
    config_manager: ConfigManager | None = None,
) -> bool:
    """Persist ``show_dashboard_widget`` for ``module_id`` in ``ConfigManager``."""
    cfg = config_manager if config_manager is not None else get_config_manager()
    section = dict(cfg.get_section(module_id) or {})
    section[DASHBOARD_WIDGET_VISIBLE_KEY] = bool(visible)
    cfg.set_section(module_id, section)
    return bool(cfg.save_config(cfg.get_all()))


@dataclass(frozen=True, slots=True)
class ModuleMetadata:
    """Declarative metadata describing a ModuSlot module."""

    id: str
    name: str
    version: str
    description: str = ""
    author: str = ""
    icon: str = ""
    entry_point: str = ""
    dependencies: dict[str, str] = field(default_factory=dict)
    soft_dependencies: dict[str, str] = field(default_factory=dict)
    python_dependencies: list[str] = field(default_factory=list)
    has_view: bool = True
    api_version: str = "1.0.0"
    url: str | None = None
    update_url: str | None = None

    def __post_init__(self) -> None:
        if not self.id.strip():
            msg = "ModuleMetadata.id must be a non-empty string."
            raise ValueError(msg)
        if not self.name.strip():
            msg = "ModuleMetadata.name must be a non-empty string."
            raise ValueError(msg)
        if not self.version.strip():
            msg = "ModuleMetadata.version must be a non-empty string."
            raise ValueError(msg)
        if not self.api_version.strip():
            msg = "ModuleMetadata.api_version must be a non-empty string."
            raise ValueError(msg)
        object.__setattr__(
            self,
            "dependencies",
            normalize_dependency_map(self.dependencies),
        )
        object.__setattr__(
            self,
            "soft_dependencies",
            normalize_dependency_map(self.soft_dependencies),
        )


ModuleManifest = ModuleMetadata


class ModuleState(Enum):
    """Lifecycle states of a ModuSlot module."""

    UNLOADED = "unloaded"
    LOADED = "loaded"
    ENABLED = "enabled"
    DISABLED = "disabled"
    ERROR = "error"


class BaseEngine(QObject):
    """Background computational engine executed inside an isolated worker QThread.

    Subclasses must never touch or reference PySide6 GUI widgets directly.
    """

    started = Signal()
    stopped = Signal()
    error_occurred = Signal(str)
    status_updated = Signal(dict)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._db_conn: sqlite3.Connection | None = None
        self._event_bus: EventBus | None = None
        self._running = False

    @property
    def db_conn(self) -> sqlite3.Connection | None:
        """Return the module's isolated SQLite connection, if initialized."""
        return self._db_conn

    @property
    def event_bus(self) -> EventBus | None:
        """Return the shared EventBus reference, if initialized."""
        return self._event_bus

    @property
    def is_running(self) -> bool:
        """Return True while the background engine is actively running."""
        return self._running

    def initialize(
        self,
        db_conn: sqlite3.Connection | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        """Store resource handles and prepare the engine for execution."""
        self._db_conn = db_conn
        self._event_bus = event_bus

    def start(self) -> None:
        """Start background execution and emit ``started``."""
        self._running = True
        self.started.emit()

    def stop(self) -> None:
        """Stop background execution cleanly and emit ``stopped``."""
        self._running = False
        self.stopped.emit()

    def teardown(self) -> None:
        """Stop if active and release resource references."""
        if self._running:
            self.stop()
        self._db_conn = None
        self._event_bus = None


class BaseView(QWidget):
    """Primary visual canvas rendered in the central QStackedWidget on the GUI thread."""

    def __init__(
        self,
        engine: BaseEngine | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._active = False

    @property
    def engine(self) -> BaseEngine | None:
        """Return the decoupled background engine wired to this view."""
        return self._engine

    @engine.setter
    def engine(self, value: BaseEngine | None) -> None:
        self._engine = value

    @property
    def is_active(self) -> bool:
        """Return True when this view is currently active in the workspace stack."""
        return self._active

    def get_ribbon_actions(self) -> list[QAction | QWidget]:
        """Return contextual actions or widgets for the 76px Ribbon."""
        return []

    def get_dock_widget(self) -> QWidget | None:
        """Return an optional properties widget for the 280px Right Properties Dock."""
        return None

    def on_activated(self) -> None:
        """Non-destructive hook invoked when the user navigates to this view."""
        self._active = True

    def on_deactivated(self) -> None:
        """Non-destructive hook invoked when the user navigates away from this view."""
        self._active = False

    def is_dirty(self) -> bool:
        """Return True if the view has unsaved document changes."""
        return False

    def save_document(self, path: Path) -> bool:
        """Serialize the active document to ``path``."""
        del path
        return False

    def load_document(self, path: Path) -> bool:
        """Deserialize a document from ``path``."""
        del path
        return False


class BaseModule(ABC):
    """Abstract microkernel contract defining a loadable ModuSlot module."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        self.metadata = metadata
        self.state = ModuleState.UNLOADED
        self._engine: BaseEngine | None = None
        self._view: BaseView | None = None
        self._event_bus: EventBus | None = None
        self._db_manager: DatabaseManager | None = None
        self._module_manager: object | None = None

    def set_module_manager(self, module_manager: object | None) -> None:
        """Bind the owning ``ModuleManager`` instance for runtime dependency lookups."""
        self._module_manager = module_manager

    @property
    def module_manager(self) -> object | None:
        """Return the owning ``ModuleManager`` instance, if bound by the loader."""
        return self._module_manager

    @property
    def engine(self) -> BaseEngine | None:
        """Return the module's engine instance once initialized."""
        return self._engine

    def get_engine(self) -> BaseEngine | None:
        """Return the module's engine instance once initialized."""
        return self._engine

    @property
    def view(self) -> BaseView | None:
        """Return the module's view instance once initialized."""
        return self._view

    def get_view(self) -> BaseView | None:
        """Return the module's view instance once initialized, or ``None`` if headless."""
        return self._view

    def get_id(self) -> str:
        """Return the module's unique identifier from metadata."""
        return self.metadata.id

    def get_document_name(self) -> str | None:
        """Return the active document display name for the shell window title, or ``None``."""
        return None

    def is_dirty(self) -> bool:
        """Return True if the module currently has unsaved document modifications.

        Invoked by ``MainWindow.closeEvent()`` during application shutdown and by
        ``ModuleManager.set_module_enabled(module_id, False)`` before runtime
        module deactivation/teardown.
        """
        if self._view is not None:
            return self._view.is_dirty()
        return False

    def prompt_save_dialog(self) -> bool:
        """Prompt the user to save or discard unsaved document changes.

        Invoked by ``MainWindow.closeEvent()`` during application shutdown and by
        ``ModuleManager.set_module_enabled(module_id, False)`` before runtime
        module deactivation/teardown.

        Returns ``True`` if it is safe to proceed (changes saved or discarded),
        or ``False`` if the user cancelled the operation.
        """
        if self._view is not None:
            view_prompt = getattr(self._view, "prompt_save_dialog", None)
            if callable(view_prompt):
                return bool(view_prompt())
        return True

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return optional status bar widgets mounted while this module is active."""
        return []

    @abstractmethod
    def create_engine(self) -> BaseEngine:
        """Instantiate and return the module's ``BaseEngine`` subclass."""

    @abstractmethod
    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Instantiate and return the module's ``BaseView`` subclass, or ``None`` if headless."""

    def get_preference_widget(self) -> QWidget | None:
        """Return an optional preferences widget contributed to the Module Settings tab."""
        return None

    def is_dashboard_widget_visible(
        self,
        config_manager: ConfigManager | None = None,
    ) -> bool:
        """Return whether this module's dashboard widget should be shown.

        Reads ``show_dashboard_widget`` from the module's persisted configuration
        (defaulting to ``True``).
        """
        cfg = config_manager
        if cfg is None:
            ctx = getattr(self, "_context", None)
            if ctx is not None:
                cfg = getattr(ctx, "config", None)
        if cfg is None:
            cfg = getattr(self, "_config_manager", None)
        return get_dashboard_widget_visible(self.get_id(), config_manager=cfg)

    def get_dashboard_widget(self) -> QWidget | None:
        """Return a summary or quick-launch card/widget to display on the central Dashboard.

        Return ``None`` if the module does not contribute a dashboard card.
        """
        return None

    def get_menu_items(self) -> dict[str, list[QAction]]:
        """Return optional menu actions keyed by top-level menu name (e.g. ``'View'``).

        The host shell dynamically injects these actions when the module becomes active
        and removes them when navigating to another module.
        """
        return {}

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Return dynamic menu actions keyed by top-level menu name (e.g. ``'File'``, ``'Tools'``).

        Defaults to ``get_menu_items()`` for backward compatibility with existing modules.
        """
        return self.get_menu_items()

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return ordered actions, widgets, or separators to populate the top button bar.

        Maintains backward compatibility with legacy ``get_ribbon_groups()`` and
        ``BaseView.get_ribbon_actions()`` by flattening group dictionaries with
        separator actions between consecutive groups.
        """
        legacy_groups_getter = getattr(self, "get_ribbon_groups", None)
        if callable(legacy_groups_getter):
            groups = legacy_groups_getter()
            if isinstance(groups, list) and groups:
                return self._flatten_legacy_ribbon_groups(groups)

        if self._view is not None:
            view_groups_getter = getattr(self._view, "get_ribbon_groups", None)
            if callable(view_groups_getter):
                groups = view_groups_getter()
                if isinstance(groups, list) and groups:
                    return self._flatten_legacy_ribbon_groups(groups)
            view_actions = self._view.get_ribbon_actions()
            if view_actions:
                return list(view_actions)
        return []

    @staticmethod
    def _flatten_legacy_ribbon_groups(groups: list[dict[str, object]]) -> list[QAction | QWidget]:
        flattened: list[QAction | QWidget] = []
        for group in groups:
            if not isinstance(group, dict):
                continue
            raw_actions = group.get("actions", [])
            if not isinstance(raw_actions, list) or not raw_actions:
                continue
            if flattened:
                sep = QAction()
                sep.setSeparator(True)
                flattened.append(sep)
            for item in raw_actions:
                if isinstance(item, (QAction, QWidget)):
                    flattened.append(item)
        return flattened

    def get_dock_widget(self) -> tuple[str, QDockWidget, Qt.DockWidgetArea] | None:
        """Return an optional ``(title, dock_widget, area)`` for dynamic shell dock mounting.

        When provided, ``MainWindow`` mounts the returned ``QDockWidget`` in ``area`` while
        this module is active, registers a dynamic ``View -> <title>`` toggle action, and
        removes/hides the dock when switching to another module.
        """
        return None

    def get_translations(self, locale: str) -> dict[str, str]:
        """Return optional module-scoped translation strings for ``locale``.

        Modules may also place JSON catalogs in ``modules/<id>/i18n/<locale>.json`` or
        ``modules/<id>/assets/i18n/<locale>.json``.
        """
        del locale
        return {}

    def get_default_config(self) -> dict[str, Any]:
        """Return optional default configuration settings for this module's namespace."""
        return {}

    def get_help_topics(self) -> list[HelpTopic]:
        """Return optional ``HelpTopic`` entries contributed by this module."""
        return []

    def get_active_help_topic_id(self) -> str | None:
        """Return a context-sensitive ``HelpTopic`` ID for ``F1`` when this module is active."""
        return None

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return ``(panel_title, panel_widget)`` to populate the single right-hand side dock.

        If ``panel_widget`` is ``None``, the side dock is hidden for this module.
        For backward compatibility during migration, if a legacy ``get_properties_pane()``
        method or view-level ``get_dock_widget()`` returns a ``QWidget``, it is exposed
        under the default ``"Properties"`` title.
        """
        legacy_getter = getattr(self, "get_properties_pane", None)
        if callable(legacy_getter):
            legacy_widget = legacy_getter()
            if isinstance(legacy_widget, QWidget):
                return ("Properties", legacy_widget)
        if self._view is not None:
            view_widget = self._view.get_dock_widget()
            if view_widget is not None:
                return ("Properties", view_widget)
        return ("", None)

    def initialize(self, event_bus: EventBus, db_manager: DatabaseManager) -> None:
        """Wire the engine, isolated DB connection, EventBus, and view."""
        self._event_bus = event_bus
        self._db_manager = db_manager
        db_conn = db_manager.get_connection(self.metadata.id)

        engine = self.create_engine()
        engine.initialize(db_conn=db_conn, event_bus=event_bus)
        view = self.create_view(engine)

        self._engine = engine
        self._view = view
        self.state = ModuleState.LOADED

    def teardown(self) -> None:
        """Cleanly tear down the engine and reset module state to UNLOADED."""
        if self._engine is not None:
            self._engine.teardown()
        self._engine = None
        self._view = None
        self._event_bus = None
        self._db_manager = None
        self.state = ModuleState.UNLOADED
