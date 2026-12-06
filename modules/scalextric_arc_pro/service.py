"""Background BLE driver and telemetry service for Scalextric ARC PRO powerbases."""

from __future__ import annotations

import asyncio
import importlib
import json
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

from modules.scalextric_arc_pro.io_bridge import publish_arc_pro_lap_event
from moduslot.core.logger import get_logger
from moduslot.services.mqtt_service import MqttService

_logger = get_logger("modules.scalextric_arc_pro.service")

# Scalextric ARC PRO BLE GATT UUIDs (hrabbit/scalextric-arcpro-api)
ARC_PRO_SERVICE_UUID = "00003b08-0000-1000-8000-00805f9b34fb"
THROTTLE_CHAR_UUID = "00003b09-0000-1000-8000-00805f9b34fb"
COMMAND_CHAR_UUID = "00003b0a-0000-1000-8000-00805f9b34fb"
SLOT_CHAR_UUID = "00003b0b-0000-1000-8000-00805f9b34fb"
HEARTBEAT_CHAR_UUID = "00003b0c-0000-1000-8000-00805f9b34fb"
FIRMWARE_REV_CHAR_UUID = "00002a26-0000-1000-8000-00805f9b34fb"

MAX_LANES = 6
MAX_THROTTLE_RAW = 63
COMMAND_PACKET_LENGTH = 20


@dataclass(frozen=True, slots=True)
class LapEvent:
    """Typed optical lap timing trigger event from an ARC PRO powerbase."""

    device_id: str
    lane_id: int
    lap_time_ms: int
    timestamp: float


@dataclass(frozen=True, slots=True)
class ControllerEvent:
    """Typed wireless hand controller input event from an ARC PRO powerbase."""

    device_id: str
    controller_id: int
    throttle_raw: int
    brake_pressed: bool
    lane_change_pressed: bool


@dataclass(frozen=True, slots=True)
class HeartbeatEvent:
    """Periodic health, battery, and track-power status from an ARC PRO powerbase."""

    device_id: str
    battery_percent: int | None
    track_power: bool
    timestamp: float


def parse_throttle_packet(device_id: str, data: bytes) -> list[ControllerEvent]:
    """Parse a 6-byte ARC PRO throttle notification into ``ControllerEvent`` records.

    Per the ``hrabbit/scalextric-arcpro-api`` wire format, each byte ``i`` (0..5)
    encodes controller ``i + 1``:
      - Bits 0..5 (``0x3F``): raw throttle position (0..63)
      - Bit 6 (``0x40``): brake button pressed
      - Bit 7 (``0x80``): lane-change button pressed
    """
    if len(data) < MAX_LANES:
        msg = f"Expected at least {MAX_LANES} bytes for throttle packet, got {len(data)}."
        raise ValueError(msg)

    events: list[ControllerEvent] = []
    for index in range(MAX_LANES):
        raw_byte = data[index]
        events.append(
            ControllerEvent(
                device_id=device_id,
                controller_id=index + 1,
                throttle_raw=raw_byte & 0x3F,
                brake_pressed=bool(raw_byte & 0x40),
                lane_change_pressed=bool(raw_byte & 0x80),
            )
        )
    return events


def parse_slot_packet(
    device_id: str,
    data: bytes,
    *,
    timestamp: float | None = None,
) -> LapEvent:
    """Parse an 8-byte ARC PRO optical slot/lap notification into a ``LapEvent``.

    Wire layout:
      - Byte 0: event/command opcode
      - Byte 1: lane / car slot ID (1..6)
      - Bytes 2..5: 32-bit unsigned little-endian lap duration in milliseconds
      - Bytes 6..7: auxiliary sensor flags
    """
    if len(data) < 6:
        msg = f"Expected at least 6 bytes for slot/lap packet, got {len(data)}."
        raise ValueError(msg)

    lane_id = int(data[1])
    if lane_id < 1 or lane_id > MAX_LANES:
        msg = f"Invalid lane_id {lane_id} in ARC PRO slot packet."
        raise ValueError(msg)

    lap_time_ms = int(struct.unpack_from("<I", data, 2)[0])
    event_ts = time.time() if timestamp is None else float(timestamp)
    return LapEvent(
        device_id=device_id,
        lane_id=lane_id,
        lap_time_ms=lap_time_ms,
        timestamp=event_ts,
    )


def parse_heartbeat_packet(
    device_id: str,
    data: bytes,
    *,
    timestamp: float | None = None,
) -> HeartbeatEvent:
    """Parse an ARC PRO status/heartbeat packet into a ``HeartbeatEvent``.

    Wire layout:
      - Byte 0: bit 0 indicates track power enabled
      - Byte 1 (optional): battery percentage (0..100, or ``0xFF`` if unavailable)
    """
    if len(data) < 1:
        msg = "Heartbeat packet cannot be empty."
        raise ValueError(msg)

    track_power = bool(data[0] & 0x01)
    battery_percent: int | None = None
    if len(data) >= 2 and data[1] <= 100:
        battery_percent = int(data[1])

    event_ts = time.time() if timestamp is None else float(timestamp)
    return HeartbeatEvent(
        device_id=device_id,
        battery_percent=battery_percent,
        track_power=track_power,
        timestamp=event_ts,
    )


def build_command_packet(
    track_power_enabled: bool,
    lane_power_limits: dict[int, int] | None = None,
) -> bytes:
    """Build a 20-byte ARC PRO command packet encoding track power and lane limits."""
    payload = bytearray(COMMAND_PACKET_LENGTH)
    payload[0] = 0x01 if track_power_enabled else 0x00
    limits = lane_power_limits or {}
    for lane_id in range(1, MAX_LANES + 1):
        pct = max(0, min(100, int(limits.get(lane_id, 100))))
        scaled = round((pct / 100.0) * MAX_THROTTLE_RAW)
        payload[lane_id] = scaled if track_power_enabled else 0
    return bytes(payload)


ClientFactory = Callable[[str], Any]


def _default_bleak_client_factory(mac_address: str) -> Any:
    bleak_mod = importlib.import_module("bleak")
    return bleak_mod.BleakClient(mac_address)


class ArcProService(QThread):
    """Asynchronous BLE driver running in a dedicated ``QThread``."""

    lap_triggered = Signal(object)
    controller_updated = Signal(object)
    heartbeat_received = Signal(object)
    connection_state_changed = Signal(str, str)
    service_state_changed = Signal(bool)

    def __init__(
        self,
        mqtt_service: MqttService | None = None,
        client_factory: ClientFactory | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._mqtt_service = mqtt_service
        self._client_factory: ClientFactory = (
            client_factory if client_factory is not None else _default_bleak_client_factory
        )
        self._lock = threading.RLock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_ready = threading.Event()
        self._stop_requested = False

        self._clients: dict[str, Any] = {}
        self._device_states: dict[str, str] = {}
        self._track_power: dict[str, bool] = {}
        self._lane_limits: dict[str, dict[int, int]] = {}
        self._last_commands: dict[str, bytes] = {}

    @property
    def device_states(self) -> dict[str, str]:
        """Return a snapshot mapping ``device_id`` to connection state."""
        with self._lock:
            return dict(self._device_states)

    def get_device_state(self, device_id: str) -> str:
        """Return the current connection state for ``device_id``."""
        with self._lock:
            return self._device_states.get(device_id, "disconnected")

    def get_last_command(self, device_id: str) -> bytes | None:
        """Return the last encoded 20-byte command packet generated for ``device_id``."""
        with self._lock:
            return self._last_commands.get(device_id)

    def _set_device_state(self, device_id: str, state: str) -> None:
        with self._lock:
            self._device_states[device_id] = state
        self.connection_state_changed.emit(device_id, state)
        self._publish_mqtt(
            f"moduslot/hardware/arcpro/{device_id}/status",
            {"device_id": device_id, "state": state, "timestamp": time.time()},
        )

    def _publish_mqtt(self, topic: str, payload: dict[str, Any]) -> None:
        if self._mqtt_service is None:
            return
        if getattr(self._mqtt_service, "is_connected", None) is False:
            return
        try:
            self._mqtt_service.publish(topic, json.dumps(payload))
        except Exception as exc:
            _logger.debug("Skipping MQTT publish to %s: %s", topic, exc)

    def wait_until_ready(self, timeout: float = 1.0) -> bool:
        """Block briefly until the worker ``asyncio`` event loop is running."""
        return self._loop_ready.wait(timeout=timeout)

    def run(self) -> None:
        """Run an isolated ``asyncio`` event loop for BLE operations inside this QThread."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            if self._stop_requested:
                loop.close()
                self._stop_requested = False
                return
            self._loop = loop
        self.service_state_changed.emit(True)
        stop_was_requested = False
        try:
            with self._lock:
                if self._stop_requested:
                    stop_was_requested = True
                else:
                    loop.call_soon(self._loop_ready.set)
            if not stop_was_requested:
                loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                try:
                    loop.run_until_complete(
                        asyncio.wait_for(
                            asyncio.gather(*pending, return_exceptions=True),
                            timeout=0.5,
                        )
                    )
                except (TimeoutError, asyncio.CancelledError):
                    _logger.debug("Timed out waiting for %d BLE tasks to cancel.", len(pending))
            loop.close()
            with self._lock:
                stop_was_requested = self._stop_requested
                self._loop = None
                self._stop_requested = False
            self._loop_ready.clear()
            if not stop_was_requested:
                self.service_state_changed.emit(False)

    def stop(self, timeout_ms: int = 2000) -> None:
        """Alias for ``stop_service()`` to cleanly disconnect and terminate the BLE worker."""
        self.stop_service(timeout_ms=timeout_ms)

    def stop_service(self, timeout_ms: int = 2000) -> None:
        """Disconnect active BLE clients, stop the asyncio loop, and join the thread."""
        with self._lock:
            self._stop_requested = True
            loop = self._loop
            device_ids = list(self._clients.keys())

        if loop is not None and not loop.is_closed():
            if loop.is_running():
                for device_id in device_ids:
                    fut = asyncio.run_coroutine_threadsafe(self._disconnect_async(device_id), loop)
                    try:
                        fut.result(timeout=1.0)
                    except Exception as exc:
                        _logger.debug(
                            "Disconnect during shutdown for %s failed: %s", device_id, exc
                        )
            loop.call_soon_threadsafe(loop.stop)

        if self.isRunning():
            self.wait(timeout_ms)

        with self._lock:
            self._stop_requested = False
            self._clients.clear()
            stale_ids = [
                dev_id for dev_id, state in self._device_states.items() if state != "disconnected"
            ]

        for dev_id in stale_ids:
            self._set_device_state(dev_id, "disconnected")

        self.service_state_changed.emit(False)

    def _schedule_coro(self, coro: Any) -> bool:
        with self._lock:
            loop = self._loop
        if loop is None or not loop.is_running():
            coro.close()
            return False
        asyncio.run_coroutine_threadsafe(coro, loop)
        return True

    def connect_device(self, device_id: str, mac_address: str) -> None:
        """Schedule an asynchronous BLE connection to ``mac_address`` for ``device_id``."""
        self._set_device_state(device_id, "connecting")
        if not self._schedule_coro(self._connect_async(device_id, mac_address)):
            _logger.debug(
                "BLE event loop not running; marking %s disconnected until service starts.",
                device_id,
            )
            self._set_device_state(device_id, "disconnected")

    def disconnect_device(self, device_id: str) -> None:
        """Schedule an asynchronous BLE disconnect for ``device_id``."""
        if not self._schedule_coro(self._disconnect_async(device_id)):
            with self._lock:
                self._clients.pop(device_id, None)
            self._set_device_state(device_id, "disconnected")

    async def _connect_async(self, device_id: str, mac_address: str) -> None:
        try:
            client = self._client_factory(mac_address)
            await client.connect()
            with self._lock:
                self._clients[device_id] = client

            for char_uuid in (THROTTLE_CHAR_UUID, SLOT_CHAR_UUID, HEARTBEAT_CHAR_UUID):
                await client.start_notify(
                    char_uuid,
                    lambda _sender, data, cid=char_uuid: self.handle_notification(
                        device_id, cid, bytes(data)
                    ),
                )
            self._set_device_state(device_id, "connected")
        except asyncio.CancelledError:
            _logger.debug("BLE connection attempt for %s cancelled.", device_id)
            raise
        except Exception as exc:
            _logger.warning("Failed to connect ARC PRO %s (%s): %s", device_id, mac_address, exc)
            self._set_device_state(device_id, "error")

    async def _disconnect_async(self, device_id: str) -> None:
        with self._lock:
            client = self._clients.pop(device_id, None)
        if client is not None:
            try:
                await client.disconnect()
            except Exception as exc:
                _logger.debug("Error disconnecting ARC PRO %s: %s", device_id, exc)
        self._set_device_state(device_id, "disconnected")

    def set_track_power(self, device_id: str, enabled: bool) -> None:
        """Enable or disable track power for ``device_id`` and transmit command packet."""
        with self._lock:
            self._track_power[device_id] = bool(enabled)
            limits = dict(self._lane_limits.get(device_id, {}))
            packet = build_command_packet(bool(enabled), limits)
            self._last_commands[device_id] = packet
        self._schedule_coro(self._write_command_async(device_id, packet))
        self._publish_mqtt(
            f"moduslot/hardware/arcpro/{device_id}/status",
            {
                "device_id": device_id,
                "state": self.get_device_state(device_id),
                "track_power": bool(enabled),
                "timestamp": time.time(),
            },
        )

    def set_lane_power_limit(self, device_id: str, lane_id: int, max_power_percent: int) -> None:
        """Set per-lane maximum power limit (0..100%) and transmit updated command packet."""
        if lane_id < 1 or lane_id > MAX_LANES:
            msg = f"lane_id must be between 1 and {MAX_LANES}, got {lane_id}."
            raise ValueError(msg)
        clamped = max(0, min(100, int(max_power_percent)))
        with self._lock:
            device_limits = self._lane_limits.setdefault(device_id, {})
            device_limits[lane_id] = clamped
            power_enabled = self._track_power.get(device_id, True)
            packet = build_command_packet(power_enabled, device_limits)
            self._last_commands[device_id] = packet
        self._schedule_coro(self._write_command_async(device_id, packet))

    async def _write_command_async(self, device_id: str, packet: bytes) -> None:
        with self._lock:
            client = self._clients.get(device_id)
        if client is None:
            return
        try:
            await client.write_gatt_char(COMMAND_CHAR_UUID, packet)
        except Exception as exc:
            _logger.warning("Failed writing command to ARC PRO %s: %s", device_id, exc)

    def handle_notification(
        self,
        device_id: str,
        characteristic_uuid: str,
        data: bytes,
    ) -> None:
        """Decode raw BLE notification bytes, emit Qt signals, and dispatch MQTT telemetry."""
        normalized_uuid = characteristic_uuid.strip().lower()
        try:
            if normalized_uuid == SLOT_CHAR_UUID:
                lap_event = parse_slot_packet(device_id, data)
                self.lap_triggered.emit(lap_event)
                self._publish_mqtt(
                    f"moduslot/hardware/arcpro/{device_id}/lap",
                    asdict(lap_event),
                )
                publish_arc_pro_lap_event(
                    self._mqtt_service,
                    device_id=lap_event.device_id,
                    lane_id=lap_event.lane_id,
                    lap_time_ms=lap_event.lap_time_ms,
                    timestamp_s=lap_event.timestamp,
                )
            elif normalized_uuid == THROTTLE_CHAR_UUID:
                controller_events = parse_throttle_packet(device_id, data)
                for ctrl_event in controller_events:
                    self.controller_updated.emit(ctrl_event)
                    self._publish_mqtt(
                        f"moduslot/hardware/arcpro/{device_id}/controller/{ctrl_event.controller_id}",
                        asdict(ctrl_event),
                    )
            elif normalized_uuid == HEARTBEAT_CHAR_UUID:
                heartbeat = parse_heartbeat_packet(device_id, data)
                self.heartbeat_received.emit(heartbeat)
                self._publish_mqtt(
                    f"moduslot/hardware/arcpro/{device_id}/status",
                    {
                        "device_id": heartbeat.device_id,
                        "state": self.get_device_state(device_id),
                        "track_power": heartbeat.track_power,
                        "battery_percent": heartbeat.battery_percent,
                        "timestamp": heartbeat.timestamp,
                    },
                )
        except ValueError as exc:
            _logger.warning(
                "Ignoring malformed ARC PRO packet on %s (%s): %s",
                device_id,
                characteristic_uuid,
                exc,
            )
