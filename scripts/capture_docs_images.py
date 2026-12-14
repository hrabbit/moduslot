#!/usr/bin/env python3
"""On-demand headless Qt screenshot capture pipeline for ModuSlot Help & Wiki docs.

Run outside pytest with:
    QT_QPA_PLATFORM=offscreen python3 scripts/capture_docs_images.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QWidget

REPO_ROOT = Path(__file__).resolve().parents[1]


def _ensure_import_paths() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    for path_str in (str(REPO_ROOT / "src"), str(REPO_ROOT)):
        if path_str not in sys.path:
            sys.path.insert(0, path_str)


class _CaptureMqtt(QObject):
    """Lightweight connected MQTT stub for deterministic offline doc captures."""

    message_received = Signal(object)
    message_published = Signal(object)
    status_changed = Signal(str)
    activity_tick = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.is_connected = True
        self.status = "connected"

    def get_status(self) -> str:
        return "connected"

    def stop(self) -> None:
        return None

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        from moduslot.services.mqtt_service import MqttMessage

        del qos
        self.message_received.emit(
            MqttMessage(
                timestamp="2026-12-14T00:00:00Z",
                direction="rx",
                topic=topic,
                payload=payload,
                retain=retain,
            )
        )
        return True

    def subscribe(self, _topic: str, _qos: int = 0) -> None:
        return None

    def unsubscribe(self, _topic: str) -> None:
        return None

    def get_history(
        self,
        *,
        search: str = "",
        topic_prefix: str = "",
    ) -> list[object]:
        del search, topic_prefix
        return []


def _save_widget_png(widget: QWidget, dest: Path, *, width: int, height: int) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    widget.resize(width, height)
    widget.show()
    QApplication.processEvents()
    pixmap = widget.grab()
    pixmap.save(str(dest), "PNG")
    widget.hide()
    return dest


def capture_all(repo_root: Path = REPO_ROOT) -> list[Path]:
    """Capture deterministic UI screenshots for core and module help docs."""
    _ensure_import_paths()
    from modules.esp32_relay.preferences_widget import Esp32RelayPreferencesWidget
    from modules.esp32_relay.service import Esp32RelayEngine, build_esp32_endpoints
    from modules.iosimulator.service import IoSimulatorEngine
    from modules.iosimulator.simulator_window import IoSimulatorWindow
    from modules.parts_manager.engine import PartsManagerEngine
    from modules.track_designer.dock import TrackPropertiesDock
    from modules.track_designer.engine import TrackDesignerEngine
    from modules.track_designer.view import TrackDesignerView
    from moduslot.core import paths
    from moduslot.core.io_discovery import (
        IoDeviceManifest,
        IoDiscoveryRegistry,
        discovery_topic,
    )
    from moduslot.core.theme import get_theme_manager
    from moduslot.services.db import DatabaseManager
    from moduslot.services.event_bus import EventBus
    from moduslot.ui.main_window import MainWindow

    app = QApplication.instance()
    if app is None:
        app = QApplication(["moduslot-doc-capture"])

    theme_mgr = get_theme_manager()
    theme_mgr.apply_theme("Modern", "Dark")

    captured: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="moduslot_doc_capture_") as tmp_str:
        tmp_path = Path(tmp_str)
        paths.set_runtime_root(tmp_path)
        bus = EventBus()
        db_mgr = DatabaseManager()
        mqtt = _CaptureMqtt()
        registry = IoDiscoveryRegistry(event_bus=bus, mqtt_service=mqtt)

        try:
            # 1. Core Workbench shell
            main_win = MainWindow(event_bus=bus, db_manager=db_mgr, mqtt_service=mqtt)
            captured.append(
                _save_widget_png(
                    main_win,
                    repo_root
                    / "src"
                    / "moduslot"
                    / "docs"
                    / "help"
                    / "images"
                    / "main-workbench.png",
                    width=1120,
                    height=680,
                )
            )
            main_win.close()

            # 2. Track Designer -> Track Properties -> Sensors tab
            parts_engine = PartsManagerEngine(
                user_parts_dir=tmp_path / "user_parts",
                user_catalog_dir=tmp_path / "user_catalog",
            )
            parts_engine.reload_catalog()
            td_engine = TrackDesignerEngine(parts_engine=parts_engine)
            td_view = TrackDesignerView(engine=td_engine)
            piece = td_engine.place_at_position("C8205", 0.0, 0.0, snap=False)
            if piece is not None:
                td_engine.add_io_node(piece.instance_id, role="lap_gate", label="Start/Finish Gate")
                td_engine.select_piece(piece.instance_id)
            dock = td_view.properties_widget
            dock.selection_tabs.setCurrentIndex(TrackPropertiesDock.SENSORS_TAB_INDEX)
            captured.append(
                _save_widget_png(
                    dock,
                    repo_root
                    / "modules"
                    / "track_designer"
                    / "docs"
                    / "help"
                    / "images"
                    / "track-properties-sensors.png",
                    width=340,
                    height=520,
                )
            )
            td_view.close()

            # 3. Preferences -> ESP32 Relay
            esp_engine = Esp32RelayEngine(db_manager=db_mgr, mqtt_service=mqtt)
            esp_engine.bind_mqtt_lifecycle(bus)
            esp_engine.add_virtual_device("Virtual ESP32 1")
            esp_prefs = Esp32RelayPreferencesWidget(engine=esp_engine)
            captured.append(
                _save_widget_png(
                    esp_prefs,
                    repo_root
                    / "modules"
                    / "esp32_relay"
                    / "docs"
                    / "help"
                    / "images"
                    / "preferences-esp32-relay.png",
                    width=560,
                    height=460,
                )
            )
            esp_engine.shutdown()

            # 4. IO Simulator window with online ESP32 device
            manifest = IoDeviceManifest(
                module_id="esp32_relay",
                device_id="esp32_virtual_1",
                device_name="Virtual ESP32 1",
                hardware_type="esp32_relay",
                endpoints=build_esp32_endpoints(),
            )
            mqtt.publish(
                discovery_topic("esp32_relay", "esp32_virtual_1"),
                json.dumps(manifest.to_dict()),
                retain=True,
            )
            sim_engine = IoSimulatorEngine(mqtt_service=mqtt)
            sim_engine.bind_mqtt_lifecycle(bus)
            sim_win = IoSimulatorWindow(engine=sim_engine, io_registry=registry)
            captured.append(
                _save_widget_png(
                    sim_win,
                    repo_root
                    / "modules"
                    / "iosimulator"
                    / "docs"
                    / "help"
                    / "images"
                    / "io-simulator.png",
                    width=620,
                    height=680,
                )
            )
            sim_win.close()
            sim_engine.teardown()
        finally:
            db_mgr.close_all()
            paths.set_runtime_root(None)

    return captured


def main() -> int:
    """CLI entry point."""
    files = capture_all()
    for path in files:
        print(f"Captured {path.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
