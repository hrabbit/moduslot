"""Unit tests for moduslot.services.mqtt_service."""

from __future__ import annotations

import json
import socket
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import paho.mqtt.client as mqtt
import pytest
from PySide6.QtWidgets import QApplication

from moduslot.services.embedded_broker import EmbeddedMqttBroker
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import (
    MqttConfig,
    MqttMessage,
    MqttService,
    get_mqtt_service,
    reset_mqtt_service,
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _make_mock_client() -> MagicMock:
    client = MagicMock(spec=mqtt.Client)
    client.publish.return_value = SimpleNamespace(rc=mqtt.MQTT_ERR_SUCCESS)
    return client


def test_config_defaults_and_disabled_start(qapp: QApplication) -> None:
    """Disabled MqttConfig keeps service disconnected without opening a client."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    states: list[str] = []
    bus.mqtt_status_changed.connect(states.append)

    assert service.status == "disconnected"
    assert service.config.host == "127.0.0.1"
    assert service.config.port == 1883

    with patch("moduslot.services.mqtt_service.mqtt.Client") as mock_cls:
        assert service.start(MqttConfig(enabled=False)) is False
        mock_cls.assert_not_called()

    assert service.status == "disconnected"
    assert states == ["disconnected"]


def test_lifecycle_connect_disconnect_and_error_states(qapp: QApplication) -> None:
    """start/stop and paho callbacks transition status and relay to EventBus."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    bus_states: list[str] = []
    bus.mqtt_status_changed.connect(bus_states.append)

    mock_client = _make_mock_client()
    service.subscribe("sensors/lane1", qos=1)

    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client),
    ):
        started = service.start(MqttConfig(host="192.168.1.10", port=1884, client_id="sf-test"))
        assert started is True
        mock_client.connect.assert_called_once_with("192.168.1.10", 1884, 60)
        mock_client.loop_start.assert_called_once()
        assert service.status == "connecting"

        # Simulate successful broker connection
        mock_client.on_connect(mock_client, None, None, SimpleNamespace(is_failure=False), None)
        assert service.status == "connected"
        mock_client.subscribe.assert_any_call("moduslot/toast", qos=0)
        mock_client.subscribe.assert_any_call("moduslot/+/toast", qos=0)
        mock_client.subscribe.assert_any_call("sensors/lane1", qos=1)

        # Simulate rejected connection and unexpected/clean disconnects
        mock_client.on_connect(mock_client, None, None, SimpleNamespace(is_failure=True), None)
        assert service.status == "error"

        mock_client.on_disconnect(mock_client, None, None, 1, None)
        assert service.status == "error"

        mock_client.on_disconnect(mock_client, None, None, 0, None)
        assert service.status == "disconnected"

        # Restarting while active stops existing client first
        service.start()
        assert mock_client.loop_stop.call_count == 1
        assert mock_client.disconnect.call_count == 1

        service.stop()
        assert mock_client.loop_stop.call_count == 2
        assert mock_client.disconnect.call_count == 2

    assert bus_states[:4] == ["connecting", "connected", "error", "error"]


def test_start_handles_connect_exception(qapp: QApplication) -> None:
    """Connection errors during start() set status to error cleanly."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    mock_client = _make_mock_client()
    mock_client.connect.side_effect = OSError("connection refused")

    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client),
    ):
        assert service.start(host="10.0.0.2", port=1885) is False

    assert service.config.host == "10.0.0.2"
    assert service.config.port == 1885
    assert service.status == "error"


def test_start_handles_connection_refused_gracefully_and_retries(
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """ConnectionRefusedError retries briefly and transitions to offline without crashing."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    mock_client = _make_mock_client()
    mock_client.connect.side_effect = ConnectionRefusedError(111, "Connection refused")

    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client),
        patch("moduslot.services.mqtt_service.time.sleep") as mock_sleep,
        caplog.at_level("WARNING", logger="moduslot.services.mqtt"),
    ):
        result = service.start(host="127.0.0.1", port=1883, retry_attempts=2, retry_delay_s=0.01)

    assert result is False
    assert service.status == "offline"
    assert mock_client.connect.call_count == 2
    mock_sleep.assert_called_once_with(0.01)
    assert any("continuing offline" in rec.message for rec in caplog.records)

    # Succeeding on retry connects cleanly
    retry_client = _make_mock_client()
    retry_client.connect.side_effect = [ConnectionRefusedError(111, "starting"), None]
    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=retry_client),
        patch("moduslot.services.mqtt_service.time.sleep"),
    ):
        assert service.start(host="127.0.0.1", port=1883, retry_attempts=2, retry_delay_s=0.01)
        assert retry_client.connect.call_count == 2
        retry_client.loop_start.assert_called_once()
        service.stop()


def test_publish_subscribe_and_activity_ticks(qapp: QApplication) -> None:
    """Publishing and receiving decode payloads, update history, and emit activity_tick."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    mock_client = _make_mock_client()

    received: list[MqttMessage] = []
    published: list[MqttMessage] = []
    ticks: list[int] = []
    service.message_received.connect(received.append)
    service.message_published.connect(published.append)
    service.activity_tick.connect(lambda: ticks.append(1))

    # Publishing while disconnected returns False
    assert service.publish("track/cmd", "start") is False

    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client),
    ):
        service.start()
        assert service.subscribe("track/telemetry", qos=1) is True
        mock_client.on_connect(mock_client, None, None, 0, None)

        assert service.publish("track/cmd", b"go", qos=1, retain=True) is True
        assert len(published) == 1
        assert published[0].direction == "outgoing"
        assert published[0].payload == "go"
        assert published[0].qos == 1
        assert published[0].retain is True

        # Failed publish rc returns False and does not record
        mock_client.publish.return_value = SimpleNamespace(rc=mqtt.MQTT_ERR_NO_CONN)
        assert service.publish("track/cmd", "fail") is False
        assert len(published) == 1

        # Incoming message callback
        incoming = SimpleNamespace(
            topic="track/telemetry",
            payload=b'{"lap": 4}',
            qos=0,
            retain=False,
        )
        mock_client.on_message(mock_client, None, incoming)
        assert len(received) == 1
        assert received[0].direction == "incoming"
        assert received[0].topic == "track/telemetry"
        assert received[0].payload == '{"lap": 4}'

        service.stop()

    assert len(ticks) == 2

    with pytest.raises(ValueError, match="non-empty"):
        service.subscribe("   ")
    with pytest.raises(ValueError, match="non-empty"):
        service.publish("", "payload")


def test_history_ring_buffer_filtering_and_clear(qapp: QApplication) -> None:
    """Telemetry history enforces maxlen, supports prefix/search filters, and clears cleanly."""
    assert qapp is not None
    service = MqttService(event_bus=EventBus(), history_maxlen=3)
    mock_client = _make_mock_client()

    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client),
    ):
        service.start()
        mock_client.on_connect(mock_client, None, None, 0, None)

        service.publish("sensors/lane1", "lap-1")
        service.publish("sensors/lane2", "lap-2")
        service.publish("race/state", "GREEN")
        service.publish("sensors/lane1", "LAP-3")

        history = service.get_history()
        assert len(history) == 3
        assert [m.payload for m in history] == ["lap-2", "GREEN", "LAP-3"]

        by_prefix = service.get_history(topic_prefix="sensors/")
        assert [m.payload for m in by_prefix] == ["lap-2", "LAP-3"]

        by_search = service.get_history(search="green")
        assert [m.topic for m in by_search] == ["race/state"]

        service.clear_history()
        assert service.get_history() == []
        service.stop()


def test_toast_topic_bridge_to_event_bus(qapp: QApplication) -> None:
    """Incoming messages on moduslot/toast and moduslot/+/toast emit EventBus.toast_requested."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    mock_client = _make_mock_client()
    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=True),
        patch("moduslot.services.mqtt_service.mqtt.Client", return_value=mock_client),
    ):
        service.start()

        # JSON toast on moduslot/toast
        toast_payload_1 = json.dumps(
            {"title": "Race Ready", "message": "Lights out", "level": "success"}
        ).encode()
        msg1 = SimpleNamespace(
            topic="moduslot/toast",
            payload=toast_payload_1,
            qos=0,
            retain=False,
        )
        mock_client.on_message(mock_client, None, msg1)

        # JSON toast with invalid level on moduslot/<module>/toast falls back to info
        toast_payload_2 = json.dumps(
            {"title": "Timing", "message": "Sensor ok", "level": "invalid"}
        ).encode()
        msg2 = SimpleNamespace(
            topic="moduslot/timing/toast",
            payload=toast_payload_2,
            qos=0,
            retain=False,
        )
        mock_client.on_message(mock_client, None, msg2)

        # Plain-text toast and non-dict JSON toast
        msg3 = SimpleNamespace(
            topic="moduslot/toast",
            payload=b"Plain alert text",
            qos=0,
            retain=False,
        )
        msg4 = SimpleNamespace(
            topic="moduslot/toast",
            payload=b'["list-payload"]',
            qos=0,
            retain=False,
        )
        mock_client.on_message(mock_client, None, msg3)
        mock_client.on_message(mock_client, None, msg4)

        # Non-toast topic should not trigger toast_requested
        msg5 = SimpleNamespace(
            topic="moduslot/a/b/toast",
            payload=b"ignored",
            qos=0,
            retain=False,
        )
        mock_client.on_message(mock_client, None, msg5)
        service.stop()

    assert toasts == [
        ("Race Ready", "Lights out", "success"),
        ("Timing", "Sensor ok", "info"),
        ("MQTT Notification", "Plain alert text", "info"),
        ("MQTT Notification", '["list-payload"]', "info"),
    ]


def test_mqtt_service_singleton_and_reset(qapp: QApplication) -> None:
    """get_mqtt_service returns a singleton until reset_mqtt_service is called."""
    assert qapp is not None
    first = get_mqtt_service()
    second = get_mqtt_service()
    assert first is second

    reset_mqtt_service()
    third = get_mqtt_service()
    assert third is not first


def test_start_spawns_embedded_broker_and_connects_client_bridge(
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """MqttService.start() launches EmbeddedMqttBroker when port is idle and bridges pub/sub."""
    assert qapp is not None
    port = _find_free_port()
    bus = EventBus()
    service = MqttService(event_bus=bus)
    received: list[MqttMessage] = []
    service.message_received.connect(received.append)

    try:
        with caplog.at_level("INFO", logger="moduslot.services.mqtt"):
            started = service.start(
                MqttConfig(enabled=True, host="127.0.0.1", port=port, client_id="sf-embed-test")
            )
        assert started is True
        assert service.is_embedded_broker_running is True
        assert service.status == "connected"
        assert any("Started embedded MQTT broker" in rec.message for rec in caplog.records)

        assert service.subscribe("moduslot/test/ping", qos=1) is True
        time.sleep(0.05)
        assert service.publish("moduslot/test/ping", "pong", qos=1) is True

        deadline = time.monotonic() + 2.0
        while not received and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.02)

        assert len(received) == 1
        assert received[0].topic == "moduslot/test/ping"
        assert received[0].payload == "pong"
    finally:
        service.stop()

    assert service.is_embedded_broker_running is False
    assert service.status == "disconnected"


def test_start_detects_external_broker_and_skips_embedded_launch(
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When a broker is already listening on host:port, MqttService connects without spawning."""
    assert qapp is not None
    port = _find_free_port()
    external_broker = EmbeddedMqttBroker(host="127.0.0.1", port=port)
    assert external_broker.start() is True

    service = MqttService(event_bus=EventBus())
    try:
        with caplog.at_level("INFO", logger="moduslot.services.mqtt"):
            started = service.start(
                MqttConfig(enabled=True, host="127.0.0.1", port=port, client_id="sf-ext-test")
            )
        assert started is True
        assert service.is_embedded_broker_running is False
        assert any("External MQTT broker detected" in rec.message for rec in caplog.records)

        deadline = time.monotonic() + 2.0
        while service.status != "connected" and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.02)
        assert service.status == "connected"

        service.stop()
        assert service.status == "disconnected"
        # External broker must remain running after MqttService stops
        assert external_broker.is_running() is True
    finally:
        service.stop()
        external_broker.stop()


def test_start_handles_embedded_broker_bind_failure(qapp: QApplication) -> None:
    """Embedded broker bind errors return False, set status to error, and record last_error."""
    assert qapp is not None
    service = MqttService(event_bus=EventBus())
    fake_broker = MagicMock(spec=EmbeddedMqttBroker)
    fake_broker.start.return_value = False
    fake_broker.last_error = "Address already in use"

    with (
        patch("moduslot.services.mqtt_service._is_port_listening", return_value=False),
        patch("moduslot.services.mqtt_service.EmbeddedMqttBroker", return_value=fake_broker),
    ):
        assert service.start(MqttConfig(enabled=True, host="127.0.0.1", port=18899)) is False

    assert service.status == "error"
    assert service.last_error == "Address already in use"
    assert service.is_embedded_broker_running is False


def test_start_is_idempotent_when_already_running(
    qapp: QApplication,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Calling start() while already running does not relaunch or duplicate broker logs."""
    assert qapp is not None
    port = _find_free_port()
    service = MqttService(event_bus=EventBus())
    cfg = MqttConfig(enabled=True, host="127.0.0.1", port=port, client_id="sf-idempotent-test")

    try:
        with caplog.at_level("DEBUG", logger="moduslot.services.mqtt"):
            assert service.start(cfg) is True
            assert service.is_running is True
            assert service.start(cfg) is True
            assert service.start() is True

        broker_logs = [
            rec for rec in caplog.records if "Started embedded MQTT broker" in rec.message
        ]
        ignored_logs = [
            rec
            for rec in caplog.records
            if "MQTT service is already running; start() ignored." in rec.message
        ]
        assert len(broker_logs) == 1
        assert len(ignored_logs) == 2
    finally:
        service.stop()

    assert service.is_running is False


def test_handle_message_toast_json_and_plain_text_fallback(qapp: QApplication) -> None:
    """_handle_message parses JSON toast fields and falls back for raw/partial payloads."""
    assert qapp is not None
    bus = EventBus()
    service = MqttService(event_bus=bus)
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    # Structured JSON across all supported levels
    for level in ("info", "success", "warning", "error"):
        payload = json.dumps(
            {
                "title": f"Level {level}",
                "message": f"Payload for {level}",
                "level": level,
            }
        )
        service._handle_message("moduslot/toast", payload)

    # Default level when omitted on wildcard moduslot/+/toast
    service._handle_message(
        "moduslot/hardware/toast",
        json.dumps({"title": "Sensor Triggered", "message": "Car crossed Finish Line on Lane 1"}),
    )

    # JSON object missing required title/message falls back to MQTT Notification
    service._handle_message("moduslot/toast", json.dumps({"title": "Only Title"}))

    # Plain-text string fallback
    service._handle_message("moduslot/toast", "Raw hardware status ping")

    assert toasts == [
        ("Level info", "Payload for info", "info"),
        ("Level success", "Payload for success", "success"),
        ("Level warning", "Payload for warning", "warning"),
        ("Level error", "Payload for error", "error"),
        ("Sensor Triggered", "Car crossed Finish Line on Lane 1", "info"),
        ("MQTT Notification", '{"title": "Only Title"}', "info"),
        ("MQTT Notification", "Raw hardware status ping", "info"),
    ]


def test_publish_toast_roundtrip_via_embedded_broker(qapp: QApplication) -> None:
    """Publishing JSON and plain-text to moduslot/toast triggers EventBus.toast_requested."""
    assert qapp is not None
    port = _find_free_port()
    bus = EventBus()
    service = MqttService(event_bus=bus)
    toasts: list[tuple[str, str, str]] = []
    bus.toast_requested.connect(lambda t, m, lvl: toasts.append((t, m, lvl)))

    try:
        assert service.start(
            MqttConfig(enabled=True, host="127.0.0.1", port=port, client_id="sf-toast-rt")
        )
        time.sleep(0.05)

        json_payload = json.dumps(
            {
                "title": "Sensor Triggered",
                "message": "Car crossed Finish Line on Lane 1",
                "level": "success",
            }
        )
        assert service.publish("moduslot/toast", json_payload) is True
        assert service.publish("moduslot/toast", "Plain toast alert") is True

        deadline = time.monotonic() + 2.0
        while len(toasts) < 2 and time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.02)

        assert ("Sensor Triggered", "Car crossed Finish Line on Lane 1", "success") in toasts
        assert ("MQTT Notification", "Plain toast alert", "info") in toasts
    finally:
        service.stop()


def test_mqtt_unsubscribe_callbacks_and_idempotency() -> None:
    """unsubscribe() removes single or all callbacks, handles unknown topics, and works offline."""
    bus = EventBus()
    service = MqttService(event_bus=bus)
    fake_client = MagicMock()
    service._client = fake_client
    service._set_status("connected")

    received_a: list[tuple[str, bytes]] = []
    received_b: list[tuple[str, bytes]] = []

    def _cb_a(topic: str, payload: bytes) -> None:
        received_a.append((topic, payload))

    def _cb_b(topic: str, payload: bytes) -> None:
        received_b.append((topic, payload))

    service.subscribe("moduslot/io/command/#", callback=_cb_a)
    service.subscribe("moduslot/io/command/#", callback=_cb_b)
    service._handle_message("moduslot/io/command/dev/ep", b'{"state":"on"}')
    assert len(received_a) == 1
    assert len(received_b) == 1

    # Unsubscribing only _cb_a keeps _cb_b active and does not unsubscribe broker yet
    service.unsubscribe("moduslot/io/command/#", callback=_cb_a)
    fake_client.unsubscribe.assert_not_called()
    service._handle_message("moduslot/io/command/dev/ep", b'{"state":"off"}')
    assert len(received_a) == 1
    assert len(received_b) == 2

    # Unsubscribing with callback=None removes remaining callbacks and unsubscribes client
    service.unsubscribe("moduslot/io/command/#")
    fake_client.unsubscribe.assert_called_once_with("moduslot/io/command/#")
    service._handle_message("moduslot/io/command/dev/ep", b'{"state":"on"}')
    assert len(received_b) == 2

    # Unknown / empty topics and disconnected state are safe no-ops
    service.unsubscribe("nonexistent/topic")
    service.unsubscribe("")
    service._set_status("disconnected")
    service.unsubscribe("moduslot/io/command/#")
