"""Unit and integration tests for slotforge.services.embedded_broker."""

from __future__ import annotations

import socket
import threading
import time

import paho.mqtt.client as mqtt
import pytest

from slotforge.services.embedded_broker import (
    EmbeddedMqttBroker,
    encode_remaining_length,
    topic_matches,
)


def _find_free_port() -> int:
    """Bind an ephemeral TCP port on loopback and return its port number."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_topic_matches_exact_and_wildcards() -> None:
    """topic_matches supports exact matches, '+' single-level, and '#' multi-level wildcards."""
    # Exact match
    assert topic_matches("slotforge/lane/1", "slotforge/lane/1") is True
    assert topic_matches("slotforge/lane/1", "slotforge/lane/2") is False
    assert topic_matches("slotforge/lane", "slotforge/lane/1") is False

    # Single-level wildcard '+'
    assert topic_matches("slotforge/+/lap", "slotforge/lane1/lap") is True
    assert topic_matches("slotforge/+/lap", "slotforge/lane2/lap") is True
    assert topic_matches("slotforge/+/lap", "slotforge/lane1/sector/lap") is False
    assert topic_matches("+/+/+", "a/b/c") is True

    # Multi-level wildcard '#'
    assert topic_matches("#", "any/topic/here") is True
    assert topic_matches("slotforge/#", "slotforge/a/b/c") is True
    assert topic_matches("slotforge/hardware/#", "slotforge/hardware") is True
    assert topic_matches("slotforge/hardware/#", "slotforge/other") is False

    # Invalid/edge cases
    assert topic_matches("", "a/b") is False
    assert topic_matches("a/b", "") is False
    assert topic_matches("#", "$SYS/broker/uptime") is False
    assert topic_matches("+/uptime", "$SYS/uptime") is False
    assert topic_matches("a/#/b", "a/x/b") is False


def test_encode_remaining_length_boundaries() -> None:
    """encode_remaining_length encodes 1- to 4-byte MQTT lengths and rejects invalid values."""
    assert encode_remaining_length(0) == b"\x00"
    assert encode_remaining_length(127) == b"\x7f"
    assert encode_remaining_length(128) == b"\x80\x01"
    assert encode_remaining_length(16383) == b"\xff\x7f"
    assert encode_remaining_length(16384) == b"\x80\x80\x01"
    assert encode_remaining_length(2_097_152) == b"\x80\x80\x80\x01"

    with pytest.raises(ValueError, match="Invalid MQTT remaining length"):
        encode_remaining_length(-1)
    with pytest.raises(ValueError, match="Invalid MQTT remaining length"):
        encode_remaining_length(268_435_456)


def test_broker_lifecycle_bind_restart_and_port_release() -> None:
    """EmbeddedMqttBroker binds cleanly, supports idempotent start/stop, and releases port."""
    port = _find_free_port()
    broker = EmbeddedMqttBroker(host="127.0.0.1", port=port)

    assert broker.is_running() is False
    assert broker.host == "127.0.0.1"
    assert broker.port == port

    assert broker.start() is True
    assert broker.is_running() is True
    assert broker.last_error is None
    # Idempotent start when already running
    assert broker.start() is True

    # Verify TCP port is accepting connections
    with socket.create_connection(("127.0.0.1", port), timeout=1.0):
        pass

    broker.stop()
    assert broker.is_running() is False
    # Idempotent stop when already stopped
    broker.stop()

    # Port must be released and immediately re-bindable (SO_REUSEADDR)
    broker2 = EmbeddedMqttBroker(host="127.0.0.1", port=port)
    assert broker2.start() is True
    assert broker2.is_running() is True
    broker2.stop()


def test_broker_start_returns_false_on_port_conflict() -> None:
    """Starting EmbeddedMqttBroker on an already-bound port fails gracefully with last_error."""
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", 0))
    blocker.listen(1)
    occupied_port = int(blocker.getsockname()[1])

    try:
        broker = EmbeddedMqttBroker(host="127.0.0.1", port=occupied_port)
        assert broker.start() is False
        assert broker.is_running() is False
        assert broker.last_error is not None
    finally:
        blocker.close()


def test_broker_pubsub_wildcards_qos_retained_unsubscribe_and_ping() -> None:
    """Two MQTT clients exchange QoS 0/1, wildcard, retained, and unsubscribed messages."""
    port = _find_free_port()
    broker = EmbeddedMqttBroker(host="127.0.0.1", port=port)
    assert broker.start() is True

    received: list[tuple[str, str, int, bool]] = []
    sub_connected = threading.Event()
    sub_subscribed = threading.Event()
    sub_unsubscribed = threading.Event()
    pub_connected = threading.Event()
    msg_event = threading.Event()

    subscriber = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="test-subscriber",
    )
    publisher = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="test-publisher",
    )

    def _on_sub_connect(_client, _userdata, _flags, reason_code, _props=None) -> None:
        if reason_code == 0:
            sub_connected.set()

    def _on_sub_subscribe(_client, _userdata, _mid, _reason_codes, _props=None) -> None:
        sub_subscribed.set()

    def _on_sub_unsubscribe(_client, _userdata, _mid, _reason_codes, _props=None) -> None:
        sub_unsubscribed.set()

    def _on_sub_message(_client, _userdata, message) -> None:
        received.append(
            (
                message.topic,
                message.payload.decode("utf-8"),
                int(message.qos),
                bool(message.retain),
            )
        )
        msg_event.set()

    def _on_pub_connect(_client, _userdata, _flags, reason_code, _props=None) -> None:
        if reason_code == 0:
            pub_connected.set()

    subscriber.on_connect = _on_sub_connect
    subscriber.on_subscribe = _on_sub_subscribe
    subscriber.on_unsubscribe = _on_sub_unsubscribe
    subscriber.on_message = _on_sub_message
    publisher.on_connect = _on_pub_connect

    try:
        subscriber.connect("127.0.0.1", port, keepalive=30)
        subscriber.loop_start()
        publisher.connect("127.0.0.1", port, keepalive=30)
        publisher.loop_start()

        assert sub_connected.wait(timeout=3.0)
        assert pub_connected.wait(timeout=3.0)

        # Publish a retained message before subscribing to that topic
        info_ret = publisher.publish("slotforge/state", "READY", qos=1, retain=True)
        info_ret.wait_for_publish(timeout=2.0)

        # Subscribe with exact, '+', and '#' filters
        subscriber.subscribe(
            [
                ("slotforge/state", 1),
                ("slotforge/lane/+/lap", 1),
                ("telemetry/#", 0),
            ]
        )
        assert sub_subscribed.wait(timeout=3.0)

        # Retained message should arrive on subscribe
        deadline = time.monotonic() + 2.0
        while len(received) < 1 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ("slotforge/state", "READY", 1, True) in received

        # Publish QoS 1 matching '+' wildcard
        info_q1 = publisher.publish("slotforge/lane/3/lap", "4.215", qos=1)
        info_q1.wait_for_publish(timeout=2.0)

        # Publish QoS 0 matching '#' wildcard
        info_q0 = publisher.publish("telemetry/power/volts", "14.2", qos=0)
        info_q0.wait_for_publish(timeout=2.0)

        # Publish non-matching topic (should not be delivered)
        publisher.publish("unrelated/topic", "ignored", qos=0)

        deadline = time.monotonic() + 2.0
        while len(received) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)

        topics_payloads = [(t, p) for t, p, _q, _r in received]
        assert ("slotforge/lane/3/lap", "4.215") in topics_payloads
        assert ("telemetry/power/volts", "14.2") in topics_payloads
        assert all(t != "unrelated/topic" for t, _p in topics_payloads)

        # Unsubscribe from telemetry/# and verify subsequent publish is not delivered
        subscriber.unsubscribe("telemetry/#")
        assert sub_unsubscribed.wait(timeout=3.0)

        count_before = len(received)
        publisher.publish("telemetry/power/amps", "1.8", qos=0)
        time.sleep(0.15)
        assert len(received) == count_before

        # Clear retained message with empty payload
        publisher.publish("slotforge/state", "", qos=0, retain=True)
        time.sleep(0.1)

        # Raw PINGREQ -> PINGRESP verification over TCP
        with socket.create_connection(("127.0.0.1", port), timeout=1.0) as raw_sock:
            # Minimal MQTT 3.1.1 CONNECT packet (client_id="p")
            raw_sock.sendall(b"\x10\x0d\x00\x04MQTT\x04\x02\x00\x3c\x00\x01p")
            assert raw_sock.recv(4) == b"\x20\x02\x00\x00"
            # PINGREQ -> PINGRESP
            raw_sock.sendall(b"\xc0\x00")
            assert raw_sock.recv(2) == b"\xd0\x00"
            # DISCONNECT
            raw_sock.sendall(b"\xe0\x00")
    finally:
        publisher.loop_stop()
        publisher.disconnect()
        subscriber.loop_stop()
        subscriber.disconnect()
        broker.stop()
