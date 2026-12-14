"""Central Qt Signal/Slot EventBus for internal ModuSlot UI and service events."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal


class EventBus(QObject):
    """Thread-safe application-wide event relay using Qt Signals/Slots."""

    toast_requested = Signal(str, str, str)
    status_badge_updated = Signal(str, str)
    active_module_changed = Signal(str)
    mqtt_status_changed = Signal(str)
    message_inspector_toggled = Signal(bool)
    preferences_updated = Signal(dict)
    units_changed = Signal(str)
    language_changed = Signal(str)
    module_order_changed = Signal(list)
    ribbon_style_changed = Signal(str)
    toolbar_style_changed = Signal(str)
    document_state_changed = Signal()
    space_saved = Signal(str)
    track_saved = Signal(str)
    log_emitted = Signal(str, str)
    preferences_requested = Signal(str)
    inspect_part_requested = Signal(str, str)
    module_switch_requested = Signal(str, dict)
    dashboard_changed = Signal()
    help_requested = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)


_event_bus_lock = threading.Lock()
_event_bus_instance: EventBus | None = None


def get_event_bus() -> EventBus:
    """Return the process-wide ``EventBus`` singleton."""
    global _event_bus_instance
    with _event_bus_lock:
        if _event_bus_instance is None:
            _event_bus_instance = EventBus()
        return _event_bus_instance


def reset_event_bus() -> None:
    """Reset the global ``EventBus`` singleton (primarily for testing)."""
    global _event_bus_instance
    with _event_bus_lock:
        _event_bus_instance = None
