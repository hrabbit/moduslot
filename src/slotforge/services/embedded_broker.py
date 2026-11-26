"""Pure-Python, zero-dependency embedded MQTT 3.1.1 broker daemon for SlotForge."""

from __future__ import annotations

import asyncio
import contextlib
import struct
import threading
from dataclasses import dataclass, field

from slotforge.core.logger import get_logger

_logger = get_logger("services.embedded_broker")

# MQTT 3.1.1 Control Packet Types (upper 4 bits of fixed header byte 1)
_PKT_CONNECT = 1
_PKT_CONNACK = 2
_PKT_PUBLISH = 3
_PKT_PUBACK = 4
_PKT_SUBSCRIBE = 8
_PKT_SUBACK = 9
_PKT_UNSUBSCRIBE = 10
_PKT_UNSUBACK = 11
_PKT_PINGREQ = 12
_PKT_PINGRESP = 13
_PKT_DISCONNECT = 14


def topic_matches(topic_filter: str, topic_name: str) -> bool:
    """Return True if ``topic_name`` matches an MQTT 3.1.1 ``topic_filter``.

    Supports exact matches, single-level wildcards (``+``), and multi-level
    wildcards (``#``).
    """
    if not topic_filter or not topic_name:
        return False

    # Per MQTT 3.1.1 Section 4.7.2, wildcards at the root must not match $-prefixed topics.
    if topic_name.startswith("$") and topic_filter[0] in {"+", "#"}:
        return False

    if topic_filter == "#":
        return True

    filter_levels = topic_filter.split("/")
    topic_levels = topic_name.split("/")

    for idx, f_level in enumerate(filter_levels):
        if f_level == "#":
            # '#' is only valid as the final level of a filter
            return idx == len(filter_levels) - 1
        if idx >= len(topic_levels):
            return False
        if f_level != "+" and f_level != topic_levels[idx]:
            return False

    # Handle parent match for multi-level wildcard, e.g. 'a/b/#' matching 'a/b'
    if len(filter_levels) == len(topic_levels) + 1 and filter_levels[-1] == "#":
        return True

    return len(filter_levels) == len(topic_levels)


def encode_remaining_length(length: int) -> bytes:
    """Encode an MQTT 3.1.1 variable-byte Remaining Length field (1 to 4 bytes)."""
    if length < 0 or length > 268_435_455:
        msg = f"Invalid MQTT remaining length: {length}"
        raise ValueError(msg)

    out = bytearray()
    while True:
        encoded_byte = length % 128
        length //= 128
        if length > 0:
            encoded_byte |= 0x80
        out.append(encoded_byte)
        if length == 0:
            break
    return bytes(out)


async def _read_remaining_length(reader: asyncio.StreamReader) -> int:
    """Read and decode an MQTT 3.1.1 variable-byte Remaining Length from ``reader``."""
    multiplier = 1
    value = 0
    for _ in range(4):
        raw = await reader.readexactly(1)
        encoded_byte = raw[0]
        value += (encoded_byte & 0x7F) * multiplier
        if (encoded_byte & 0x80) == 0:
            return value
        multiplier *= 128
    msg = "Malformed MQTT Remaining Length (exceeds 4 bytes)."
    raise ValueError(msg)


def _encode_utf8_string(text: str) -> bytes:
    """Encode a UTF-8 string with a 2-byte big-endian length prefix."""
    raw = text.encode("utf-8")
    return struct.pack("!H", len(raw)) + raw


def _decode_utf8_string(data: bytes, offset: int) -> tuple[str, int]:
    """Decode a length-prefixed UTF-8 string from ``data`` at ``offset``."""
    if offset + 2 > len(data):
        msg = "Truncated MQTT UTF-8 string length."
        raise ValueError(msg)
    (length,) = struct.unpack("!H", data[offset : offset + 2])
    end = offset + 2 + length
    if end > len(data):
        msg = "Truncated MQTT UTF-8 string payload."
        raise ValueError(msg)
    return data[offset + 2 : end].decode("utf-8", errors="replace"), end


def _build_publish_packet(
    topic: str,
    payload: bytes,
    *,
    qos: int = 0,
    retain: bool = False,
    packet_id: int | None = None,
) -> bytes:
    """Construct a wire-format MQTT 3.1.1 PUBLISH packet."""
    flags = ((qos & 0x03) << 1) | (0x01 if retain else 0x00)
    header_byte = (_PKT_PUBLISH << 4) | flags
    var_header = bytearray(_encode_utf8_string(topic))
    if qos > 0:
        pid = 1 if packet_id is None else packet_id
        var_header.extend(struct.pack("!H", pid & 0xFFFF))
    body = bytes(var_header) + payload
    return bytes([header_byte]) + encode_remaining_length(len(body)) + body


@dataclass(slots=True, eq=False)
class _ClientSession:
    """State for a single connected MQTT client."""

    writer: asyncio.StreamWriter
    client_id: str = ""
    subscriptions: dict[str, int] = field(default_factory=dict)
    next_packet_id: int = 1
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def allocate_packet_id(self) -> int:
        """Allocate the next non-zero 16-bit MQTT packet identifier."""
        pid = self.next_packet_id
        self.next_packet_id = (self.next_packet_id % 65535) + 1
        return pid

    async def send(self, packet: bytes) -> None:
        """Write raw packet bytes to the client stream safely."""
        async with self.write_lock:
            if self.writer.is_closing():
                return
            self.writer.write(packet)
            await self.writer.drain()


class EmbeddedMqttBroker:
    """Lightweight pure-Python MQTT 3.1.1 broker running in a background daemon thread."""

    def __init__(self, host: str = "127.0.0.1", port: int = 1883) -> None:
        self._host = host
        self._port = int(port)
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.Server | None = None
        self._clients: set[_ClientSession] = set()
        self._client_tasks: set[asyncio.Task[None]] = set()
        self._retained: dict[str, bytes] = {}
        self._running = False
        self._last_error: str | None = None
        self._state_lock = threading.Lock()
        self._started_event = threading.Event()

    @property
    def host(self) -> str:
        """Return the configured bind host."""
        return self._host

    @property
    def port(self) -> int:
        """Return the active listening port."""
        return self._port

    @property
    def last_error(self) -> str | None:
        """Return the last startup error message, if any."""
        with self._state_lock:
            return self._last_error

    def is_running(self) -> bool:
        """Return True if the embedded broker server socket is actively accepting connections."""
        with self._state_lock:
            return self._running

    def start(self, timeout: float = 5.0) -> bool:
        """Start broker server loop in a background thread. Blocks until socket bound or timeout."""
        with self._state_lock:
            if self._running:
                return True
            self._last_error = None
            self._started_event.clear()

            thread = threading.Thread(
                target=self._run_thread,
                name=f"slotforge-mqtt-broker-{self._port}",
                daemon=True,
            )
            self._thread = thread

        thread.start()
        if not self._started_event.wait(timeout=timeout):
            with self._state_lock:
                self._last_error = (
                    f"Timed out starting embedded MQTT broker on {self._host}:{self._port}"
                )
            _logger.error(self._last_error)
            self.stop()
            return False

        return self.is_running()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop all active client connections and close the server socket."""
        with self._state_lock:
            loop = self._loop
            thread = self._thread
            if not self._running and loop is None and thread is None:
                return
            self._running = False

        if loop is not None and not loop.is_closed():
            future = asyncio.run_coroutine_threadsafe(self._shutdown_async(), loop)
            with contextlib.suppress(Exception):
                future.result(timeout=timeout)
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(loop.stop)

        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

        with self._state_lock:
            self._thread = None
            self._loop = None
            self._server = None
            self._clients.clear()
            self._client_tasks.clear()

    def _run_thread(self) -> None:
        """Background daemon thread entrypoint running the broker's asyncio event loop."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._state_lock:
            self._loop = loop

        try:
            loop.run_until_complete(self._start_server_async())
            if self.is_running():
                loop.run_forever()
        except Exception as exc:
            with self._state_lock:
                self._running = False
                self._last_error = str(exc)
            self._started_event.set()
            _logger.error(
                "Embedded MQTT broker error on %s:%s: %s",
                self._host,
                self._port,
                exc,
            )
        finally:
            with contextlib.suppress(Exception):
                loop.run_until_complete(self._shutdown_async())
            with contextlib.suppress(Exception):
                loop.close()
            with self._state_lock:
                self._running = False
                self._loop = None
                self._server = None

    async def _start_server_async(self) -> None:
        """Bind the TCP listener with SO_REUSEADDR and signal startup completion."""
        try:
            server = await asyncio.start_server(
                self._on_client_connected,
                host=self._host,
                port=self._port,
                reuse_address=True,
            )
        except OSError as exc:
            with self._state_lock:
                self._running = False
                self._last_error = str(exc)
            _logger.warning(
                "Failed to bind embedded MQTT broker on %s:%s: %s",
                self._host,
                self._port,
                exc,
            )
            self._started_event.set()
            return

        if server.sockets:
            bound_port = server.sockets[0].getsockname()[1]
            self._port = int(bound_port)

        with self._state_lock:
            self._server = server
            self._running = True

        self._started_event.set()

    async def _shutdown_async(self) -> None:
        """Close the listening server and terminate all active client sessions."""
        server = self._server
        self._server = None

        if server is not None:
            server.close()
            with contextlib.suppress(Exception):
                await server.wait_closed()

        clients = list(self._clients)
        self._clients.clear()
        for session in clients:
            with contextlib.suppress(Exception):
                session.writer.close()

        tasks = list(self._client_tasks)
        self._client_tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            with contextlib.suppress(Exception):
                await asyncio.gather(*tasks, return_exceptions=True)

        for session in clients:
            with contextlib.suppress(Exception):
                await session.writer.wait_closed()

    def _on_client_connected(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Track and spawn a handler task for each incoming TCP client."""
        task = asyncio.create_task(self._handle_client(reader, writer))
        self._client_tasks.add(task)
        task.add_done_callback(self._client_tasks.discard)

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """Read and dispatch MQTT 3.1.1 control packets for a single client connection."""
        session = _ClientSession(writer=writer)
        self._clients.add(session)
        try:
            while True:
                first_byte_raw = await reader.readexactly(1)
                first_byte = first_byte_raw[0]
                packet_type = (first_byte >> 4) & 0x0F
                flags = first_byte & 0x0F
                remaining_length = await _read_remaining_length(reader)
                body = await reader.readexactly(remaining_length) if remaining_length > 0 else b""

                if packet_type == _PKT_CONNECT:
                    await self._handle_connect(session, body)
                elif packet_type == _PKT_PUBLISH:
                    await self._handle_publish(session, flags, body)
                elif packet_type == _PKT_PUBACK:
                    continue
                elif packet_type == _PKT_SUBSCRIBE:
                    await self._handle_subscribe(session, body)
                elif packet_type == _PKT_UNSUBSCRIBE:
                    await self._handle_unsubscribe(session, body)
                elif packet_type == _PKT_PINGREQ:
                    await session.send(bytes([_PKT_PINGRESP << 4, 0x00]))
                elif packet_type == _PKT_DISCONNECT:
                    break
                else:
                    _logger.debug("Ignoring unsupported MQTT packet type: %d", packet_type)
        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError, OSError):
            pass
        except asyncio.CancelledError:
            raise
        except ValueError as exc:
            _logger.debug("Closing MQTT client due to malformed packet: %s", exc)
        finally:
            self._clients.discard(session)
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()

    async def _handle_connect(self, session: _ClientSession, body: bytes) -> None:
        """Process MQTT CONNECT and reply with CONNACK (Return Code 0: Accepted)."""
        _protocol_name, offset = _decode_utf8_string(body, 0)
        if offset + 4 > len(body):
            msg = "Truncated MQTT CONNECT variable header."
            raise ValueError(msg)
        # Skip protocol level (1 byte), connect flags (1 byte), keepalive (2 bytes)
        offset += 4
        if offset < len(body):
            client_id, _ = _decode_utf8_string(body, offset)
            session.client_id = client_id

        # CONNACK: fixed header 0x20, remaining length 2, session present 0, return code 0
        await session.send(bytes([_PKT_CONNACK << 4, 0x02, 0x00, 0x00]))

    async def _handle_publish(
        self,
        session: _ClientSession,
        flags: int,
        body: bytes,
    ) -> None:
        """Process MQTT PUBLISH (QoS 0/1), send PUBACK if QoS 1, and route to subscribers."""
        qos = (flags >> 1) & 0x03
        retain = bool(flags & 0x01)
        topic, offset = _decode_utf8_string(body, 0)

        if qos > 0:
            if offset + 2 > len(body):
                msg = "Truncated MQTT PUBLISH packet identifier."
                raise ValueError(msg)
            (packet_id,) = struct.unpack("!H", body[offset : offset + 2])
            offset += 2
            if qos == 1:
                await session.send(bytes([_PKT_PUBACK << 4, 0x02]) + struct.pack("!H", packet_id))

        payload = body[offset:]
        if retain:
            if payload:
                self._retained[topic] = payload
            else:
                self._retained.pop(topic, None)

        await self._route_publish(topic, payload, qos=qos)

    async def _route_publish(self, topic: str, payload: bytes, *, qos: int) -> None:
        """Forward a published message to all connected clients with matching subscriptions."""
        for subscriber in list(self._clients):
            matched_qos: int | None = None
            for topic_filter, sub_qos in subscriber.subscriptions.items():
                if topic_matches(topic_filter, topic):
                    effective = min(qos, sub_qos)
                    if matched_qos is None or effective > matched_qos:
                        matched_qos = effective

            if matched_qos is None:
                continue

            pid = subscriber.allocate_packet_id() if matched_qos > 0 else None
            packet = _build_publish_packet(
                topic,
                payload,
                qos=matched_qos,
                retain=False,
                packet_id=pid,
            )
            with contextlib.suppress(OSError, ConnectionError):
                await subscriber.send(packet)

    async def _handle_subscribe(self, session: _ClientSession, body: bytes) -> None:
        """Process MQTT SUBSCRIBE, register filters, reply with SUBACK, and deliver retained."""
        if len(body) < 2:
            msg = "Truncated MQTT SUBSCRIBE packet identifier."
            raise ValueError(msg)

        (packet_id,) = struct.unpack("!H", body[:2])
        offset = 2
        granted_codes: list[int] = []
        new_filters: list[tuple[str, int]] = []

        while offset < len(body):
            topic_filter, offset = _decode_utf8_string(body, offset)
            if offset >= len(body):
                msg = "Truncated MQTT SUBSCRIBE requested QoS."
                raise ValueError(msg)
            requested_qos = body[offset] & 0x03
            offset += 1
            granted = min(requested_qos, 1)
            session.subscriptions[topic_filter] = granted
            granted_codes.append(granted)
            new_filters.append((topic_filter, granted))

        suback_body = struct.pack("!H", packet_id) + bytes(granted_codes)
        suback = bytes([_PKT_SUBACK << 4]) + encode_remaining_length(len(suback_body)) + suback_body
        await session.send(suback)

        # Deliver any matching retained messages
        for topic_filter, sub_qos in new_filters:
            for retained_topic, retained_payload in list(self._retained.items()):
                if topic_matches(topic_filter, retained_topic):
                    pid = session.allocate_packet_id() if sub_qos > 0 else None
                    packet = _build_publish_packet(
                        retained_topic,
                        retained_payload,
                        qos=sub_qos,
                        retain=True,
                        packet_id=pid,
                    )
                    await session.send(packet)

    async def _handle_unsubscribe(self, session: _ClientSession, body: bytes) -> None:
        """Process MQTT UNSUBSCRIBE, remove filters, and reply with UNSUBACK."""
        if len(body) < 2:
            msg = "Truncated MQTT UNSUBSCRIBE packet identifier."
            raise ValueError(msg)

        (packet_id,) = struct.unpack("!H", body[:2])
        offset = 2
        while offset < len(body):
            topic_filter, offset = _decode_utf8_string(body, offset)
            session.subscriptions.pop(topic_filter, None)

        await session.send(bytes([_PKT_UNSUBACK << 4, 0x02]) + struct.pack("!H", packet_id))
