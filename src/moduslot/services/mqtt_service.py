"""MQTT hardware bridge, telemetry history buffer, and EventBus relay for ModuSlot."""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import paho.mqtt.client as mqtt
from PySide6.QtCore import QObject, Signal

from moduslot.core.logger import get_logger
from moduslot.services.embedded_broker import EmbeddedMqttBroker
from moduslot.services.event_bus import EventBus, get_event_bus

_logger = get_logger("services.mqtt")

DEFAULT_HISTORY_MAXLEN = 1000
TOAST_TOPICS: tuple[str, ...] = ("moduslot/toast", "moduslot/+/toast")
VALID_TOAST_LEVELS = frozenset({"info", "warning", "error", "success"})


@dataclass(frozen=True, slots=True)
class MqttMessage:
    """Immutable record of an incoming or outgoing MQTT telemetry packet."""

    timestamp: datetime
    direction: Literal["incoming", "outgoing"]
    topic: str
    payload: str
    qos: int = 0
    retain: bool = False


@dataclass(slots=True)
class MqttConfig:
    """Connection configuration for the ModuSlot MQTT client."""

    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 1883
    keepalive: int = 60
    client_id: str = "moduslot-core"


def _is_toast_topic(topic: str) -> bool:
    """Return True if ``topic`` matches ``moduslot/toast`` or ``moduslot/+/toast``."""
    parts = topic.split("/")
    if len(parts) == 2 and parts[0] == "moduslot" and parts[1] == "toast":
        return True
    return len(parts) == 3 and parts[0] == "moduslot" and bool(parts[1]) and parts[2] == "toast"


def _decode_payload(payload: str | bytes) -> str:
    """Decode raw MQTT payload bytes into a UTF-8 string."""
    if isinstance(payload, bytes):
        return payload.decode("utf-8", errors="replace")
    return payload


def _parse_toast_payload(payload: str) -> tuple[str, str, str]:
    """Parse a toast MQTT payload into ``(title, message, level)``.

    Structured JSON objects containing both ``title`` and ``message`` emit those
    fields with a validated ``level`` (defaulting to ``"info"``). Plain strings
    and non-conforming JSON fall back to ``("MQTT Notification", payload, "info")``.
    """
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return ("MQTT Notification", payload, "info")

    if (
        isinstance(parsed, dict)
        and parsed.get("title") is not None
        and parsed.get("message") is not None
    ):
        title = str(parsed["title"])
        message = str(parsed["message"])
        raw_level = str(parsed.get("level", "info")).strip().lower()
        level = raw_level if raw_level in VALID_TOAST_LEVELS else "info"
        return (title, message, level)

    return ("MQTT Notification", payload, "info")


def _is_reason_failure(reason_code: Any) -> bool:
    """Check whether a paho-mqtt v2 ReasonCode or integer return code indicates failure."""
    is_failure = getattr(reason_code, "is_failure", None)
    if is_failure is not None:
        return bool(is_failure)
    return bool(reason_code != 0)


def _resolve_connect_host(host: str) -> str:
    """Translate wildcard bind addresses into a connectable local loopback address."""
    cleaned = host.strip()
    if cleaned in {"", "0.0.0.0", "::"}:
        return "127.0.0.1"
    return cleaned


def _is_port_listening(host: str, port: int, timeout: float = 0.2) -> bool:
    """Probe whether a TCP listener is already accepting connections on ``host:port``."""
    probe_host = _resolve_connect_host(host)
    try:
        with socket.create_connection((probe_host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


class MqttService(QObject):
    """External MQTT hardware bridge with bounded telemetry history and EventBus integration."""

    status_changed = Signal(str)
    message_received = Signal(MqttMessage)
    message_published = Signal(MqttMessage)
    activity_tick = Signal()

    def __init__(
        self,
        event_bus: EventBus | None = None,
        history_maxlen: int = DEFAULT_HISTORY_MAXLEN,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._lock = threading.RLock()
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        self._history: deque[MqttMessage] = deque(maxlen=history_maxlen)
        self._config = MqttConfig()
        self._status = "disconnected"
        self._is_running = False
        self._client: mqtt.Client | None = None
        self._broker: EmbeddedMqttBroker | None = None
        self._last_error: str | None = None
        self._connected_event = threading.Event()
        self._subscriptions: dict[str, int] = {}
        self._topic_callbacks: dict[str, list[Callable[[str, bytes], None]]] = {}

        self.status_changed.connect(self._event_bus.mqtt_status_changed.emit)

    @property
    def status(self) -> str:
        """Return the current MQTT connection state."""
        with self._lock:
            return self._status

    def get_status(self) -> str:
        """Return the current MQTT connection state string."""
        return self.status

    @property
    def is_connected(self) -> bool:
        """Return True when the MQTT client is connected to the broker."""
        with self._lock:
            return self._status == "connected"

    @property
    def config(self) -> MqttConfig:
        """Return the active MQTT configuration."""
        with self._lock:
            return self._config

    @property
    def last_error(self) -> str | None:
        """Return the most recent broker or client startup error message, if any."""
        with self._lock:
            return self._last_error

    @property
    def is_running(self) -> bool:
        """Return True when the MQTT client is actively connecting or connected."""
        with self._lock:
            return self._is_running

    @property
    def is_embedded_broker_running(self) -> bool:
        """Return True if ModuSlot is actively hosting the embedded MQTT broker."""
        with self._lock:
            broker = self._broker
        return broker is not None and broker.is_running()

    def _set_status(self, new_status: str) -> None:
        with self._lock:
            self._status = new_status
            self._is_running = self._client is not None and new_status in {
                "connected",
                "connecting",
            }
        self.status_changed.emit(new_status)

    def _record_message(self, msg: MqttMessage) -> None:
        with self._lock:
            self._history.append(msg)

    def get_history(
        self,
        search: str | None = None,
        topic_prefix: str | None = None,
    ) -> list[MqttMessage]:
        """Return buffered telemetry messages optionally filtered by topic prefix and search."""
        with self._lock:
            items = list(self._history)

        if topic_prefix:
            items = [item for item in items if item.topic.startswith(topic_prefix)]

        if search:
            needle = search.lower()
            items = [
                item
                for item in items
                if needle in item.topic.lower() or needle in item.payload.lower()
            ]

        return items

    def clear_history(self) -> None:
        """Clear all buffered telemetry messages."""
        with self._lock:
            self._history.clear()

    def _stop_embedded_broker(self) -> None:
        with self._lock:
            broker = self._broker
            self._broker = None
        if broker is not None:
            broker.stop()

    def start(
        self,
        config: MqttConfig | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
        retry_attempts: int = 2,
        retry_delay_s: float = 0.05,
    ) -> bool:
        """Ensure an MQTT broker is running (embedded or external) and connect the client."""
        with self._lock:
            target_enabled = config.enabled if config is not None else self._config.enabled
            target_host = (
                host
                if host is not None
                else (config.host if config is not None else self._config.host)
            )
            target_port = (
                port
                if port is not None
                else (config.port if config is not None else self._config.port)
            )
            already_running = (
                self._is_running
                and target_enabled
                and target_host == self._config.host
                and target_port == self._config.port
            )

        if already_running:
            _logger.debug("MQTT service is already running; start() ignored.")
            return True

        if self._client is not None or self._broker is not None:
            self.stop()

        with self._lock:
            if config is not None:
                self._config = config
            if host is not None:
                self._config.host = host
            if port is not None:
                self._config.port = port
            active_config = self._config
            self._last_error = None

        self._connected_event.clear()

        if not active_config.enabled:
            self._set_status("disconnected")
            return False

        launched_broker: EmbeddedMqttBroker | None = None
        if _is_port_listening(active_config.host, active_config.port):
            _logger.info(
                "External MQTT broker detected on %s:%s. Skipping embedded broker launch.",
                active_config.host,
                active_config.port,
            )
        else:
            broker = EmbeddedMqttBroker(host=active_config.host, port=active_config.port)
            if not broker.start():
                err = broker.last_error or (
                    f"Unable to bind embedded MQTT broker on "
                    f"{active_config.host}:{active_config.port}"
                )
                _logger.error(
                    "Failed to start embedded MQTT broker on %s:%s: %s",
                    active_config.host,
                    active_config.port,
                    err,
                )
                with self._lock:
                    self._last_error = err
                self._set_status("error")
                return False
            launched_broker = broker
            with self._lock:
                self._broker = broker
            _logger.info(
                "Started embedded MQTT broker on %s:%s.",
                active_config.host,
                active_config.port,
            )

        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=active_config.client_id,
        )
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message

        with self._lock:
            self._client = client

        self._set_status("connecting")
        connect_host = _resolve_connect_host(active_config.host)
        attempts = max(1, retry_attempts)
        for attempt in range(attempts):
            try:
                client.connect(connect_host, active_config.port, active_config.keepalive)
                client.loop_start()
                if launched_broker is not None and type(client) is mqtt.Client:
                    self._connected_event.wait(timeout=2.0)
                return True
            except ConnectionRefusedError:
                if attempt + 1 < attempts and retry_delay_s > 0:
                    time.sleep(retry_delay_s)
                    continue
                _logger.warning(
                    "MQTT broker not reachable at %s:%s — continuing offline",
                    active_config.host,
                    active_config.port,
                )
                with self._lock:
                    self._client = None
                    self._last_error = (
                        f"MQTT broker not reachable at {active_config.host}:{active_config.port}"
                    )
                self._stop_embedded_broker()
                self._set_status("offline")
                return False
            except Exception as exc:
                _logger.error("Failed to start MQTT service: %s", exc)
                with self._lock:
                    self._client = None
                    self._last_error = str(exc)
                self._stop_embedded_broker()
                self._set_status("error")
                return False
        return False

    def stop(self) -> None:
        """Stop the background MQTT network loop, disconnect, and stop any embedded broker."""
        with self._lock:
            client = self._client
            broker = self._broker
            self._client = None
            self._broker = None
            self._is_running = False

        self._connected_event.clear()

        if client is not None:
            with contextlib.suppress(Exception):
                client.loop_stop()
            with contextlib.suppress(Exception):
                client.disconnect()

        if broker is not None:
            broker.stop()

        if client is not None or broker is not None:
            self._set_status("disconnected")

    def subscribe(
        self,
        topic: str,
        qos: int = 0,
        callback: Callable[[str, bytes], None] | None = None,
    ) -> bool:
        """Subscribe to ``topic`` immediately if connected, or queue for connection."""
        cleaned = topic.strip()
        if not cleaned:
            msg = "MQTT topic must be a non-empty string."
            raise ValueError(msg)

        with self._lock:
            self._subscriptions[cleaned] = qos
            if callback is not None:
                callbacks = self._topic_callbacks.setdefault(cleaned, [])
                if callback not in callbacks:
                    callbacks.append(callback)
            client = self._client

        if client is not None:
            client.subscribe(cleaned, qos=qos)
            return True
        return False

    def unsubscribe(
        self,
        topic: str,
        callback: Callable[[str, bytes], None] | None = None,
    ) -> None:
        """Unsubscribe ``callback`` (or all callbacks) from ``topic`` safely and idempotently."""
        cleaned = topic.strip()
        if not cleaned:
            return

        with self._lock:
            should_unsub = False
            if callback is not None:
                callbacks = self._topic_callbacks.get(cleaned)
                if callbacks is not None:
                    with contextlib.suppress(ValueError):
                        callbacks.remove(callback)
                    if not callbacks:
                        self._topic_callbacks.pop(cleaned, None)
                        self._subscriptions.pop(cleaned, None)
                        should_unsub = True
            else:
                existed_sub = self._subscriptions.pop(cleaned, None) is not None
                existed_cb = self._topic_callbacks.pop(cleaned, None) is not None
                should_unsub = existed_sub or existed_cb

            client = self._client if self._status == "connected" else None

        if should_unsub and client is not None:
            try:
                client.unsubscribe(cleaned)
            except Exception as exc:
                _logger.debug("Ignoring MQTT unsubscribe error for %r: %s", cleaned, exc)

    def publish(
        self,
        topic: str,
        payload: str | bytes,
        qos: int = 0,
        retain: bool = False,
    ) -> bool:
        """Publish a message to ``topic`` and record it in the telemetry buffer."""
        cleaned = topic.strip()
        if not cleaned:
            msg = "MQTT topic must be a non-empty string."
            raise ValueError(msg)

        with self._lock:
            client = self._client
            connected = self._status == "connected"

        if client is None or not connected:
            _logger.warning("Cannot publish to %r: MQTT service is not connected.", cleaned)
            return False

        info = client.publish(cleaned, payload=payload, qos=qos, retain=retain)
        rc = getattr(info, "rc", mqtt.MQTT_ERR_SUCCESS)
        if rc != mqtt.MQTT_ERR_SUCCESS:
            _logger.warning("MQTT publish to %r failed with rc=%s", cleaned, rc)
            return False

        mqtt_msg = MqttMessage(
            timestamp=datetime.now(UTC),
            direction="outgoing",
            topic=cleaned,
            payload=_decode_payload(payload),
            qos=qos,
            retain=retain,
        )
        self._record_message(mqtt_msg)
        self.message_published.emit(mqtt_msg)
        self.activity_tick.emit()
        return True

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        del userdata, flags, properties
        if _is_reason_failure(reason_code):
            _logger.warning("MQTT connection rejected with reason_code=%s", reason_code)
            self._set_status("error")
            return

        self._set_status("connected")
        self._connected_event.set()
        for toast_topic in TOAST_TOPICS:
            client.subscribe(toast_topic, qos=0)

        with self._lock:
            pending = dict(self._subscriptions)
        for topic, qos in pending.items():
            client.subscribe(topic, qos=qos)

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        del client, userdata, disconnect_flags, properties
        if _is_reason_failure(reason_code):
            _logger.warning("Unexpected MQTT disconnect with reason_code=%s", reason_code)
            self._set_status("error")
        else:
            self._set_status("disconnected")

    def _handle_message(
        self,
        topic: str,
        payload: str | bytes,
        qos: int = 0,
        retain: bool = False,
    ) -> MqttMessage:
        """Record an incoming MQTT message, emit signals, and bridge toast topics."""
        payload_text = _decode_payload(payload)
        mqtt_msg = MqttMessage(
            timestamp=datetime.now(UTC),
            direction="incoming",
            topic=str(topic),
            payload=payload_text,
            qos=int(qos),
            retain=bool(retain),
        )
        self._record_message(mqtt_msg)
        self.message_received.emit(mqtt_msg)
        self.activity_tick.emit()

        if _is_toast_topic(mqtt_msg.topic):
            title, body, level = _parse_toast_payload(payload_text)
            self._event_bus.toast_requested.emit(title, body, level)

        raw_bytes = payload if isinstance(payload, bytes) else payload_text.encode("utf-8")
        with self._lock:
            matched_callbacks = [
                cb
                for sub_topic, cbs in self._topic_callbacks.items()
                if mqtt.topic_matches_sub(sub_topic, mqtt_msg.topic)
                for cb in cbs
            ]
        for cb in matched_callbacks:
            try:
                cb(mqtt_msg.topic, raw_bytes)
            except Exception as exc:
                _logger.warning("MQTT topic callback failed for %r: %s", mqtt_msg.topic, exc)

        return mqtt_msg

    def _on_message(
        self,
        client: mqtt.Client,
        userdata: Any,
        message: Any,
    ) -> None:
        del client, userdata
        self._handle_message(
            topic=str(message.topic),
            payload=message.payload,
            qos=int(getattr(message, "qos", 0)),
            retain=bool(getattr(message, "retain", False)),
        )


_mqtt_lock = threading.Lock()
_mqtt_service_instance: MqttService | None = None


def get_mqtt_service() -> MqttService:
    """Return the process-wide ``MqttService`` singleton."""
    global _mqtt_service_instance
    with _mqtt_lock:
        if _mqtt_service_instance is None:
            _mqtt_service_instance = MqttService()
        return _mqtt_service_instance


def reset_mqtt_service() -> None:
    """Stop and reset the global ``MqttService`` singleton (primarily for testing)."""
    global _mqtt_service_instance
    with _mqtt_lock:
        if _mqtt_service_instance is not None:
            _mqtt_service_instance.stop()
            _mqtt_service_instance = None
