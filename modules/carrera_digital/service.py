"""Background ControlUnit polling driver and reactive MQTT engine for Carrera Digital."""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections.abc import Callable
from typing import Any, override

from PySide6.QtCore import QObject, QThread, Signal

from modules.carrera_digital.io_bridge import (
    CARRERA_COMMAND_WILDCARD,
    SECTOR_TO_ENDPOINT,
    clear_carrera_manifest,
    dispatch_carrera_output_command,
    publish_carrera_manifest,
)
from modules.carrera_digital.storage import (
    MODULE_ID,
    CarreraDeviceRecord,
    CarreraDeviceRepository,
)
from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.io_discovery import (
    IO_COMMAND_PREFIX,
    IoDiscoveryRegistry,
    build_address_input_payload,
)
from moduslot.core.logger import get_logger
from moduslot.modules.base import BaseEngine
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage, MqttService, get_mqtt_service

_logger = get_logger("modules.carrera_digital")

# Standard Carrera ControlUnit mode bitmask flags (carreralib.ControlUnit.Status)
FUEL_MODE = 0x01
REAL_MODE = 0x02
PIT_LANE_MODE = 0x04
LAP_COUNTER_MODE = 0x08

START_ENTER_BUTTON_ID = 2
PACE_CAR_ESC_BUTTON_ID = 1


def _decode_mode_flags(mode: int) -> dict[str, bool]:
    return {
        "FUEL_MODE": bool(mode & FUEL_MODE),
        "REAL_MODE": bool(mode & REAL_MODE),
        "PIT_LANE_MODE": bool(mode & PIT_LANE_MODE),
        "LAP_COUNTER_MODE": bool(mode & LAP_COUNTER_MODE),
    }


def _normalize_pit_tuple(pit: Any) -> tuple[bool, ...]:
    """Normalize a Status.pit bitmask int or 8-element sequence into an 8-bool tuple."""
    if isinstance(pit, int):
        return tuple(bool(pit & (1 << i)) for i in range(8))
    if isinstance(pit, (list, tuple)):
        vals = [bool(v) for v in pit[:8]]
        while len(vals) < 8:
            vals.append(False)
        return tuple(vals)
    return (False,) * 8


def _default_control_unit_factory(device_path: str) -> Any:
    """Lazily instantiate ``carreralib.ControlUnit(device_path)``."""
    from carreralib import ControlUnit

    return ControlUnit(device_path)


def scan_carrera_devices() -> list[tuple[str, str]]:
    """Run ``carreralib.connection.scan()`` and return ``[(device_path, transport_type)]``."""
    try:
        from carreralib import connection as carrera_conn
    except ImportError:
        _logger.debug("carreralib is not installed; scan returning empty list.")
        return []

    scan_fn = getattr(carrera_conn, "scan", None)
    if not callable(scan_fn):
        return []

    try:
        raw_results = list(scan_fn())
    except Exception as exc:
        _logger.warning("carreralib.connection.scan() failed: %s", exc)
        return []

    discovered: list[tuple[str, str]] = []
    for item in raw_results:
        path = str(item).strip()
        if not path:
            continue
        parts = path.replace("-", ":").split(":")
        transport = (
            "bluetooth" if (len(parts) == 6 and all(len(p) == 2 for p in parts)) else "serial"
        )
        discovered.append((path, transport))
    return discovered


class CarreraDigitalService(QThread):
    """Background polling driver for physical & virtual Carrera DIGITAL Control Units."""

    timer_triggered = Signal(str, int, int, int)  # device_id, address, timestamp, sector
    status_updated = Signal(str, dict)  # device_id, status_dict
    service_state_changed = Signal(bool)

    START_ENTER_BUTTON_ID = START_ENTER_BUTTON_ID
    PACE_CAR_ESC_BUTTON_ID = PACE_CAR_ESC_BUTTON_ID

    def __init__(
        self,
        *,
        repository: CarreraDeviceRepository,
        mqtt_service: MqttService,
        control_unit_factory: Callable[[str], Any] | None = None,
        poll_interval_s: float = 0.05,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repository = repository
        self._mqtt_service = mqtt_service
        self._cu_factory = (
            control_unit_factory
            if control_unit_factory is not None
            else _default_control_unit_factory
        )
        self._poll_interval_s = max(0.01, float(poll_interval_s))
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._units: dict[str, Any] = {}
        self._prev_pit_state: dict[str, tuple[bool, ...]] = {}
        self._last_status_snapshot: dict[str, dict[str, Any]] = {}
        self.virtual_state: dict[str, dict[str, Any]] = {}
        self._running = False

    @property
    def is_service_running(self) -> bool:
        """Return True while the CU service loop is active."""
        return self._running

    def start_service(self) -> None:
        """Start the background CU polling thread."""
        if self._running:
            return
        self._stop_event.clear()
        self._running = True
        self.service_state_changed.emit(True)
        if not self.isRunning():
            self.start()

    def stop_service(self) -> None:
        """Signal the polling loop to stop and close all open ``ControlUnit`` handles."""
        was_running = self._running
        self._stop_event.set()
        self._running = False
        if self.isRunning():
            self.wait(2000)
        self._close_all_units()
        if was_running:
            self.service_state_changed.emit(False)

    def _close_all_units(self) -> None:
        with self._lock:
            for dev_id, cu in list(self._units.items()):
                try:
                    close_fn = getattr(cu, "close", None)
                    if callable(close_fn):
                        close_fn()
                except Exception as exc:
                    _logger.debug("Error closing Carrera CU %s: %s", dev_id, exc)
            self._units.clear()

    def connect_device(self, device: CarreraDeviceRecord) -> Any | None:
        """Open a ``ControlUnit`` connection for a non-virtual device and record its version."""
        if device.is_virtual:
            self.virtual_state.setdefault(
                device.id,
                {
                    "speeds": {},
                    "brakes": {},
                    "fuels": {},
                    "positions": {},
                    "lap": 0,
                    "state": "idle",
                },
            )
            return None
        with self._lock:
            if device.id in self._units:
                return self._units[device.id]
            try:
                cu = self._cu_factory(device.device_path)
                version_fn = getattr(cu, "version", None)
                fw: str | None = None
                if callable(version_fn):
                    raw_ver = version_fn()
                    fw = (
                        raw_ver.decode("utf-8", errors="replace")
                        if isinstance(raw_ver, bytes)
                        else str(raw_ver)
                    )
                self._units[device.id] = cu
                self._repository.update_connection_timestamp(device.id, firmware_version=fw)
                return cu
            except (ConnectionError, TimeoutError, OSError, ImportError, RuntimeError) as exc:
                _logger.warning(
                    "Unable to connect Carrera CU %s (%s): %s", device.id, device.device_path, exc
                )
                return None

    def poll_once(self) -> None:
        """Execute a single non-blocking poll pass across all enabled physical devices."""
        devices = self._repository.get_enabled_devices()
        active_ids = {d.id for d in devices if not d.is_virtual}
        with self._lock:
            for stale_id in list(self._units):
                if stale_id not in active_ids:
                    cu = self._units.pop(stale_id)
                    with contextlib.suppress(Exception):
                        cu.close()

        for device in devices:
            if device.is_virtual:
                continue
            cu = self.connect_device(device)
            if cu is None:
                continue
            try:
                item = cu.poll()
                if item is not None:
                    self.process_poll_item(device.id, item)
            except (ConnectionError, TimeoutError, OSError) as exc:
                _logger.warning("Carrera CU %s poll error (%s); dropping handle.", device.id, exc)
                with self._lock:
                    dropped = self._units.pop(device.id, None)
                    if dropped is not None:
                        with contextlib.suppress(Exception):
                            dropped.close()

    def process_poll_item(self, device_id: str, item: Any) -> None:
        """Translate a ``ControlUnit.Timer`` or ``ControlUnit.Status`` item into ModuSlot events."""
        if hasattr(item, "address") and hasattr(item, "timestamp") and hasattr(item, "sector"):
            address = int(item.address)
            timestamp_ms = int(item.timestamp)
            sector = int(item.sector)
            self.timer_triggered.emit(device_id, address, timestamp_ms, sector)
            endpoint_id = SECTOR_TO_ENDPOINT.get(sector)
            if endpoint_id and self._mqtt_service.is_connected:
                payload = build_address_input_payload(
                    address,
                    sector=sector,
                    timestamp_ms=timestamp_ms,
                )
                IoDiscoveryRegistry.publish_input_event(
                    self._mqtt_service,
                    MODULE_ID,
                    device_id,
                    endpoint_id,
                    payload,
                )
                self._mqtt_service.publish(
                    f"moduslot/hardware/carrera/{device_id}/timer",
                    json.dumps(
                        {
                            "device_id": device_id,
                            "address": address,
                            "timestamp_ms": timestamp_ms,
                            "sector": sector,
                        }
                    ),
                    qos=0,
                    retain=False,
                )
            return

        if hasattr(item, "pit") and hasattr(item, "mode") and hasattr(item, "start"):
            pit_tuple = _normalize_pit_tuple(item.pit)
            prev_pit = self._prev_pit_state.get(device_id, (False,) * 8)
            now_ms = int(time.time() * 1000)
            for addr in range(8):
                if not prev_pit[addr] and pit_tuple[addr] and self._mqtt_service.is_connected:
                    IoDiscoveryRegistry.publish_input_event(
                        self._mqtt_service,
                        MODULE_ID,
                        device_id,
                        "pit_entry",
                        build_address_input_payload(addr, timestamp_ms=now_ms),
                    )
                elif prev_pit[addr] and not pit_tuple[addr] and self._mqtt_service.is_connected:
                    IoDiscoveryRegistry.publish_input_event(
                        self._mqtt_service,
                        MODULE_ID,
                        device_id,
                        "pit_exit",
                        build_address_input_payload(addr, timestamp_ms=now_ms),
                    )
            self._prev_pit_state[device_id] = pit_tuple

            mode_int = int(item.mode)
            fuel_raw = getattr(item, "fuel", ())
            fuel_list = [int(v) for v in fuel_raw] if isinstance(fuel_raw, (list, tuple)) else []
            status_dict: dict[str, Any] = {
                "device_id": device_id,
                "fuel": fuel_list,
                "start": int(item.start),
                "mode": mode_int,
                "pit": list(pit_tuple),
                "display": int(getattr(item, "display", 0)),
                "flags": _decode_mode_flags(mode_int),
            }
            changed = status_dict != self._last_status_snapshot.get(device_id)
            self._last_status_snapshot[device_id] = status_dict
            self.status_updated.emit(device_id, status_dict)
            if changed and self._mqtt_service.is_connected:
                self._mqtt_service.publish(
                    f"moduslot/hardware/carrera/{device_id}/status",
                    json.dumps(status_dict),
                    qos=0,
                    retain=False,
                )

    @override
    def run(self) -> None:
        while not self._stop_event.is_set():
            self.poll_once()
            self._stop_event.wait(self._poll_interval_s)

    # ------------------------------------------------------------------
    # ControlUnit Output Commands (Physical + Virtual)
    # ------------------------------------------------------------------
    def _ensure_virtual_bucket(self, device_id: str) -> dict[str, Any]:
        return self.virtual_state.setdefault(
            device_id,
            {"speeds": {}, "brakes": {}, "fuels": {}, "positions": {}, "lap": 0, "state": "idle"},
        )

    def _is_virtual(self, device_id: str) -> bool:
        dev = self._repository.get_device(device_id)
        return dev is not None and dev.is_virtual

    def _call_cu(self, device_id: str, method_name: str, *args: Any) -> bool:
        with self._lock:
            cu = self._units.get(device_id)
        if cu is None:
            dev = self._repository.get_device(device_id)
            if dev is None or not dev.enabled or dev.is_virtual:
                return False
            cu = self.connect_device(dev)
            if cu is None:
                return False
        fn = getattr(cu, method_name, None)
        if not callable(fn):
            return False
        try:
            fn(*args)
            return True
        except (ConnectionError, TimeoutError, OSError) as exc:
            _logger.warning("Carrera CU %s.%s failed: %s", device_id, method_name, exc)
            return False

    def start_sequence(self, device_id: str) -> bool:
        """Trigger the Control Unit start-light sequence."""
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["state"] = "start"
            return True
        return self._call_cu(device_id, "start")

    def reset_timer(self, device_id: str) -> bool:
        """Reset the Control Unit race timer."""
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["state"] = "reset"
            return True
        return self._call_cu(device_id, "reset")

    def press_button(self, device_id: str, button_id: int) -> bool:
        """Simulate a Control Unit button press (e.g., START/ENTER or PACE CAR/ESC)."""
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["last_button"] = int(button_id)
            self._ensure_virtual_bucket(device_id)["state"] = "paused"
            return True
        return self._call_cu(device_id, "press", int(button_id))

    def set_speed(self, device_id: str, address: int, value: int) -> bool:
        """Set maximum speed (``0..15``) for car ``address`` (``0..7``)."""
        addr = max(0, min(7, int(address)))
        val = max(0, min(15, int(value)))
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["speeds"][addr] = val
            return True
        return self._call_cu(device_id, "setspeed", addr, val)

    def set_brake(self, device_id: str, address: int, value: int) -> bool:
        """Set brake force (``0..15``) for car ``address`` (``0..7``)."""
        addr = max(0, min(7, int(address)))
        val = max(0, min(15, int(value)))
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["brakes"][addr] = val
            return True
        return self._call_cu(device_id, "setbrake", addr, val)

    def set_fuel(self, device_id: str, address: int, value: int) -> bool:
        """Set fuel level (``0..15``) for car ``address`` (``0..7``)."""
        addr = max(0, min(7, int(address)))
        val = max(0, min(15, int(value)))
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["fuels"][addr] = val
            return True
        return self._call_cu(device_id, "setfuel", addr, val)

    def set_position(self, device_id: str, address: int, position: int) -> bool:
        """Update Position Tower standing for car ``address``."""
        addr = max(0, min(7, int(address)))
        pos = max(1, min(8, int(position)))
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["positions"][addr] = pos
            return True
        return self._call_cu(device_id, "setpos", addr, pos)

    def set_lap(self, device_id: str, lap: int) -> bool:
        """Update Position Tower lap counter."""
        val = max(0, int(lap))
        if self._is_virtual(device_id):
            self._ensure_virtual_bucket(device_id)["lap"] = val
            return True
        return self._call_cu(device_id, "setlap", val)

    def clear_position(self, device_id: str) -> bool:
        """Clear Position Tower display."""
        if self._is_virtual(device_id):
            bucket = self._ensure_virtual_bucket(device_id)
            bucket["positions"].clear()
            bucket["lap"] = 0
            return True
        return self._call_cu(device_id, "clrpos")


class CarreraDigitalEngine(BaseEngine):
    """Reactive MQTT coordinator owning Carrera Digital repository and CU service."""

    status_changed = Signal(dict)
    devices_changed = Signal()

    def __init__(
        self,
        *,
        db_manager: DatabaseManager | None = None,
        mqtt_service: MqttService | None = None,
        config_manager: ConfigManager | None = None,
        control_unit_factory: Callable[[str], Any] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mqtt_service = mqtt_service if mqtt_service is not None else get_mqtt_service()
        self._config_manager = (
            config_manager if config_manager is not None else get_config_manager()
        )
        self._repository = CarreraDeviceRepository(db_manager=db_manager)
        self._service = CarreraDigitalService(
            repository=self._repository,
            mqtt_service=self._mqtt_service,
            control_unit_factory=control_unit_factory,
        )
        self._signals_bound = False
        self._subscribed = False
        self._service.service_state_changed.connect(lambda _running: self._emit_status())

    @property
    def repository(self) -> CarreraDeviceRepository:
        """Return the SQLite ``CarreraDeviceRepository``."""
        return self._repository

    @property
    def service(self) -> CarreraDigitalService:
        """Return the background ``CarreraDigitalService`` thread."""
        return self._service

    @property
    def is_mqtt_connected(self) -> bool:
        """Return True when the bound ``MqttService`` is connected."""
        return bool(self._mqtt_service.is_connected)

    @property
    def is_service_running(self) -> bool:
        """Return True when ``CarreraDigitalService`` is running."""
        return self._service.is_service_running

    def get_autostart(self) -> bool:
        """Return persisted ``carrera_digital.autostart`` preference (default True)."""
        return bool(self._config_manager.get(MODULE_ID, "autostart", True))

    def set_autostart(self, enabled: bool) -> None:
        """Persist ``carrera_digital.autostart`` preference."""
        self._config_manager.set(MODULE_ID, "autostart", bool(enabled))
        self._config_manager.save_config(self._config_manager.get_all())

    def bind_mqtt_lifecycle(self, event_bus: EventBus) -> None:
        """Bind reactive ``EventBus.mqtt_status_changed`` and inbound command listeners."""
        self._event_bus = event_bus
        if not self._signals_bound:
            event_bus.mqtt_status_changed.connect(self._on_mqtt_status_changed)
            self._mqtt_service.message_received.connect(self._on_mqtt_message)
            self._signals_bound = True
        if self._mqtt_service.is_connected:
            self._on_mqtt_connected()
        else:
            self._emit_status()

    def _on_mqtt_status_changed(self, status: str) -> None:
        if status == "connected":
            self._on_mqtt_connected()
        elif status in {"disconnected", "offline", "error"}:
            self._subscribed = False
            self._service.stop_service()
            self._emit_status()

    def _on_mqtt_connected(self) -> None:
        if not self._mqtt_service.is_connected:
            return
        if not self._subscribed:
            self._mqtt_service.subscribe(CARRERA_COMMAND_WILDCARD)
            self._subscribed = True
        self.publish_all_enabled_manifests()
        if self.get_autostart():
            self._service.start_service()
        self._emit_status()

    def start_service(self) -> bool:
        """Start ``CarreraDigitalService`` when MQTT is connected."""
        if not self._mqtt_service.is_connected:
            return False
        if not self._subscribed:
            self._mqtt_service.subscribe(CARRERA_COMMAND_WILDCARD)
            self._subscribed = True
        self.publish_all_enabled_manifests()
        self._service.start_service()
        self._emit_status()
        return True

    def stop_service(self) -> None:
        """Stop ``CarreraDigitalService`` cleanly."""
        self._service.stop_service()
        self._emit_status()

    def toggle_service(self) -> bool:
        """Toggle ``CarreraDigitalService`` running state."""
        if self.is_service_running:
            self.stop_service()
            return False
        return self.start_service()

    def publish_all_enabled_manifests(self) -> None:
        """Publish retained ``IoDeviceManifest`` entries for all enabled Control Units."""
        if not self._mqtt_service.is_connected:
            return
        for device in self._repository.get_all_devices():
            if device.enabled:
                publish_carrera_manifest(self._mqtt_service, device)
            else:
                clear_carrera_manifest(self._mqtt_service, device.id)

    def clear_all_manifests(self) -> None:
        """Clear retained ``IoDeviceManifest`` entries for all configured Control Units."""
        if not self._mqtt_service.is_connected:
            return
        for device in self._repository.get_all_devices():
            clear_carrera_manifest(self._mqtt_service, device.id)

    def add_device(
        self,
        *,
        name: str,
        device_path: str,
        transport_type: str | None = None,
        is_virtual: bool = False,
    ) -> CarreraDeviceRecord:
        """Persist a new Control Unit and publish its manifest if enabled & online."""
        record = self._repository.add_device(
            name=name,
            device_path=device_path,
            transport_type=transport_type,
            is_virtual=is_virtual,
        )
        if record.enabled and self._mqtt_service.is_connected:
            publish_carrera_manifest(self._mqtt_service, record)
        self.devices_changed.emit()
        self._emit_status()
        return record

    def add_virtual_device(self, name: str | None = None) -> CarreraDeviceRecord:
        """Add a Virtual Carrera CU and publish its manifest if MQTT is connected."""
        record = self._repository.add_virtual_device(name=name)
        if self._mqtt_service.is_connected:
            publish_carrera_manifest(self._mqtt_service, record)
        self.devices_changed.emit()
        self._emit_status()
        return record

    def set_device_enabled(self, device_id: str, enabled: bool) -> bool:
        """Toggle a Control Unit's enabled state and update its retained MQTT manifest."""
        updated = self._repository.set_device_enabled(device_id, enabled)
        if not updated:
            return False
        record = self._repository.get_device(device_id)
        if self._mqtt_service.is_connected:
            if enabled and record is not None:
                publish_carrera_manifest(self._mqtt_service, record)
            else:
                clear_carrera_manifest(self._mqtt_service, device_id)
        self.devices_changed.emit()
        self._emit_status()
        return True

    def rename_device(self, device_id: str, new_name: str) -> bool:
        """Rename a Control Unit and republish its manifest if enabled."""
        updated = self._repository.update_device_name(device_id, new_name)
        if not updated:
            return False
        record = self._repository.get_device(device_id)
        if record is not None and record.enabled and self._mqtt_service.is_connected:
            publish_carrera_manifest(self._mqtt_service, record)
        self.devices_changed.emit()
        return True

    def remove_device(self, device_id: str) -> bool:
        """Delete a Control Unit and clear its retained MQTT manifest."""
        removed = self._repository.remove_device(device_id)
        if not removed:
            return False
        if self._mqtt_service.is_connected:
            clear_carrera_manifest(self._mqtt_service, device_id)
        self.devices_changed.emit()
        self._emit_status()
        return True

    def _on_mqtt_message(self, message: MqttMessage) -> None:
        prefix = f"{IO_COMMAND_PREFIX}/{MODULE_ID}/"
        topic = message.topic.strip()
        if not topic.startswith(prefix):
            return
        parts = topic[len(prefix) :].split("/")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return
        device_id, endpoint_id = parts
        try:
            payload = json.loads(message.payload) if message.payload.strip() else {}
        except json.JSONDecodeError:
            payload = {"state": message.payload.strip()}
        if not isinstance(payload, dict):
            return
        dispatch_carrera_output_command(self._service, device_id, endpoint_id, payload)

    def status_summary(self) -> dict[str, Any]:
        """Return a status summary dictionary for ``CarreraStatusBarWidget``."""
        all_devs = self._repository.get_all_devices()
        enabled_devs = [d for d in all_devs if d.enabled]
        return {
            "service_running": self.is_service_running,
            "mqtt_connected": self.is_mqtt_connected,
            "enabled_devices": len(enabled_devs),
            "total_devices": len(all_devs),
        }

    def _emit_status(self) -> None:
        self.status_changed.emit(self.status_summary())

    def shutdown(self) -> None:
        """Clear manifests, stop the polling thread, and disconnect MQTT listeners."""
        self.clear_all_manifests()
        self._service.stop_service()
        if self._subscribed and self._mqtt_service.is_connected:
            self._mqtt_service.unsubscribe(CARRERA_COMMAND_WILDCARD)
        self._subscribed = False
        if self._signals_bound:
            if self._event_bus is not None:
                with contextlib.suppress(RuntimeError, TypeError):
                    self._event_bus.mqtt_status_changed.disconnect(self._on_mqtt_status_changed)
            with contextlib.suppress(RuntimeError, TypeError):
                self._mqtt_service.message_received.disconnect(self._on_mqtt_message)
            self._signals_bound = False
        self._emit_status()
