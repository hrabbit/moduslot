"""Unit tests for slotforge.services.event_bus."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from slotforge.services.event_bus import EventBus, get_event_bus, reset_event_bus


def test_event_bus_signals_and_payloads(qapp: QApplication, qtbot: QtBot) -> None:
    """All EventBus signals emit expected argument payloads to connected slots."""
    assert qapp is not None
    bus = EventBus()

    toasts: list[tuple[str, str, str]] = []
    badges: list[tuple[str, str]] = []
    modules: list[str] = []
    mqtt_states: list[str] = []
    inspector_states: list[bool] = []
    saved_spaces: list[str] = []

    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))
    bus.status_badge_updated.connect(lambda bid, txt: badges.append((bid, txt)))
    bus.active_module_changed.connect(modules.append)
    bus.mqtt_status_changed.connect(mqtt_states.append)
    bus.message_inspector_toggled.connect(inspector_states.append)
    bus.space_saved.connect(saved_spaces.append)

    with qtbot.waitSignal(bus.toast_requested, timeout=1000) as toast_blocker:
        bus.toast_requested.emit("Lap Recorded", "Lane 1: 4.321s", "success")
    assert toast_blocker.args == ["Lap Recorded", "Lane 1: 4.321s", "success"]

    with qtbot.waitSignal(bus.status_badge_updated, timeout=1000) as badge_blocker:
        bus.status_badge_updated.emit("race_engine", "RUNNING")
    assert badge_blocker.args == ["race_engine", "RUNNING"]

    with qtbot.waitSignal(bus.active_module_changed, timeout=1000) as module_blocker:
        bus.active_module_changed.emit("dashboard")
    assert module_blocker.args == ["dashboard"]

    with qtbot.waitSignal(bus.mqtt_status_changed, timeout=1000) as mqtt_blocker:
        bus.mqtt_status_changed.emit("connected")
    assert mqtt_blocker.args == ["connected"]

    with qtbot.waitSignal(bus.message_inspector_toggled, timeout=1000) as inspector_blocker:
        bus.message_inspector_toggled.emit(True)
    assert inspector_blocker.args == [True]

    with qtbot.waitSignal(bus.space_saved, timeout=1000) as space_blocker:
        bus.space_saved.emit("/tmp/spaces/garage.json")
    assert space_blocker.args == ["/tmp/spaces/garage.json"]

    assert toasts == [("Lap Recorded", "Lane 1: 4.321s", "success")]
    assert badges == [("race_engine", "RUNNING")]
    assert modules == ["dashboard"]
    assert mqtt_states == ["connected"]
    assert inspector_states == [True]
    assert saved_spaces == ["/tmp/spaces/garage.json"]


def test_event_bus_singleton_and_reset(qapp: QApplication) -> None:
    """get_event_bus returns a consistent singleton until reset_event_bus is called."""
    assert qapp is not None
    first = get_event_bus()
    second = get_event_bus()
    assert first is second

    reset_event_bus()
    third = get_event_bus()
    assert third is not first
