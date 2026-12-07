"""Unit and UI tests for Track Designer I/O Markers, serialization, and output testing."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoStack
from pytestqt.qtbot import QtBot

from modules.track_designer.canvas import TrackCanvas
from modules.track_designer.commands import AddIoNodeCommand, DeletePartsCommand
from modules.track_designer.dock import TrackPropertiesDock
from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.io_marker import compute_io_marker_world_pose
from modules.track_designer.models import IoNode, PlacedPiece, TrackCircuitGraph
from modules.track_designer.persistence import TrackSerializer
from moduslot.core.io_discovery import (
    IoDeviceManifest,
    IoDiscoveryRegistry,
    IoEndpoint,
    discovery_topic,
    event_topic,
)
from moduslot.services.event_bus import EventBus
from moduslot.services.mqtt_service import MqttMessage


class _FakeMqtt(QObject):
    message_received = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.is_connected = True
        self.published: list[tuple[str, str, int, bool]] = []

    def subscribe(self, topic: str, qos: int = 0) -> bool:
        del topic, qos
        return True

    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> bool:
        self.published.append((topic, payload, qos, retain))
        return True


def _sample_straight_part() -> dict[str, object]:
    return {
        "part_number": "C8205",
        "name": "Standard Straight 350mm",
        "brand_id": "scalextric",
        "system_id": "scalextric_sport_132",
        "category": "Straight",
        "geometry": {"type": "straight", "length_mm": 350.0, "width_mm": 156.0},
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 0.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 0.0, "y": 350.0},
                "normal": {"dx": 0.0, "dy": 1.0},
            },
        ],
        "slots": [],
    }


class _StubPartsEngine:
    def __init__(self, part: dict[str, object]) -> None:
        self._part = part

    def get_part(self, part_number: str) -> dict[str, object] | None:
        return self._part if part_number == self._part["part_number"] else None


def _make_engine_with_piece() -> tuple[TrackDesignerEngine, PlacedPiece]:
    part = _sample_straight_part()
    engine = TrackDesignerEngine(parts_engine=_StubPartsEngine(part))
    piece = PlacedPiece(
        instance_id="STR_1",
        part_number="C8205",
        system_id="scalextric_sport_132",
        brand_id="scalextric",
        position=(100.0, 200.0),
        rotation_deg=0.0,
    )
    engine.graph.add_piece(piece)
    return engine, piece


def test_track_serializer_roundtrip_and_backward_compat(tmp_path: Path) -> None:
    """TrackSerializer preserves io_nodes and defaults missing io_nodes to empty list."""
    graph = TrackCircuitGraph()
    graph.add_piece(PlacedPiece(instance_id="STR_1", part_number="C8205", position=(10.0, 20.0)))
    graph.add_io_node(
        IoNode(
            node_id="io_1",
            label="Sector 1 Gate",
            direction="input",
            role="sector_gate",
            instance_id="STR_1",
            lane="all",
            offset_mm=175.0,
            bound_endpoint="iosimulator/esp32_sim_01/sector_1_all",
        )
    )

    doc_path = tmp_path / "circuit.moduslot"
    TrackSerializer.save(graph, doc_path)
    loaded = TrackSerializer.load(doc_path)
    assert "io_1" in loaded.io_nodes
    node = loaded.io_nodes["io_1"]
    assert node.label == "Sector 1 Gate"
    assert node.offset_mm == 175.0
    assert node.bound_endpoint == "iosimulator/esp32_sim_01/sector_1_all"

    # Legacy file without io_nodes key loads cleanly
    legacy_graph = TrackSerializer.from_dict({"schema_version": "1.0", "pieces": []})
    assert legacy_graph.io_nodes == {}


def test_io_marker_transform_inheritance_and_cascade_undo() -> None:
    """Markers inherit piece move/rotate transforms and undo restores piece + attached markers."""
    engine, piece = _make_engine_with_piece()
    undo_stack = QUndoStack()

    add_cmd = AddIoNodeCommand(
        engine,
        piece.instance_id,
        label="Lap Gate",
        role="lap_gate",
        lane="all",
        offset_mm=100.0,
    )
    undo_stack.push(add_cmd)
    assert add_cmd.created_node is not None
    node = add_cmd.created_node

    wx1, wy1, rot1 = compute_io_marker_world_pose(node, piece)
    assert (wx1, wy1, rot1) == (100.0, 300.0, 0.0)

    # Move & rotate parent piece -> marker world pose updates accordingly
    piece.position = (250.0, 400.0)
    piece.rotation_deg = 90.0
    wx2, wy2, rot2 = compute_io_marker_world_pose(node, piece)
    assert round(wx2, 2) == 150.0
    assert round(wy2, 2) == 400.0
    assert rot2 == 90.0

    # Deleting parent piece cascades removal of attached markers, and undo restores both
    del_cmd = DeletePartsCommand(engine, [piece.instance_id])
    undo_stack.push(del_cmd)
    assert engine.graph.get_piece(piece.instance_id) is None
    assert engine.list_io_nodes() == []

    undo_stack.undo()
    assert engine.graph.get_piece(piece.instance_id) is not None
    assert len(engine.list_io_nodes()) == 1


def test_io_marker_dock_binding_test_output_and_canvas_pulse(qtbot: QtBot) -> None:
    """Dock binds discovered endpoints, dispatches Test Output, and canvas pulses on MQTT event."""
    engine, piece = _make_engine_with_piece()
    event_bus = EventBus()
    mqtt = _FakeMqtt()
    io_registry = IoDiscoveryRegistry(event_bus=event_bus, mqtt_service=mqtt)

    manifest = IoDeviceManifest(
        module_id="iosimulator",
        device_id="esp32_sim_01",
        device_name="ESP32 Sim",
        hardware_type="esp32_sim",
        endpoints=[
            IoEndpoint("sector_1_all", "Sector 1 Gate", "input", "trigger"),
            IoEndpoint(
                "start_gantry", "Start Gantry", "output", "lights", ["off", "red_3", "green"]
            ),
        ],
    )
    mqtt.message_received.emit(
        MqttMessage(
            timestamp="2026-12-06T00:00:00Z",
            direction="rx",
            topic=discovery_topic("iosimulator", "esp32_sim_01"),
            payload=json.dumps(manifest.to_dict()),
            retain=True,
        )
    )

    dock = TrackPropertiesDock(
        engine=engine,
        event_bus=event_bus,
        io_registry=io_registry,
        mqtt_service=mqtt,
    )
    qtbot.addWidget(dock)

    # Create an output marker bound to start_gantry and verify Test Output publishes command
    out_node = engine.add_io_node(
        piece.instance_id,
        label="Start Lights",
        role="start_lights",
        bound_endpoint="iosimulator/esp32_sim_01/start_gantry",
    )
    assert out_node is not None
    dock.show_io_node(out_node.node_id)
    assert dock.mode_stack.currentIndex() == TrackPropertiesDock.SELECTION_PAGE_INDEX
    assert dock.selection_tabs.currentIndex() == TrackPropertiesDock.SENSORS_TAB_INDEX
    assert not dock.io_output_test_container.isHidden()

    idx_red3 = dock.io_command_combo.findData("red_3")
    assert idx_red3 >= 0
    dock.io_command_combo.setCurrentIndex(idx_red3)
    dock.btn_io_test_output.click()
    assert mqtt.published
    topic, payload, _qos, retain = mqtt.published[-1]
    assert topic == "moduslot/io/command/iosimulator/esp32_sim_01/start_gantry"
    assert json.loads(payload) == {"state": "red_3"}
    assert retain is False

    # Create a bound input marker on canvas and verify live pulse on MQTT event
    in_node = engine.add_io_node(
        piece.instance_id,
        label="Sector 1",
        role="sector_gate",
        bound_endpoint="iosimulator/esp32_sim_01/sector_1_all",
    )
    assert in_node is not None
    canvas = TrackCanvas(engine=engine)
    canvas._io_registry = io_registry
    io_registry.io_event_received.connect(canvas._on_io_event_received)
    qtbot.addWidget(canvas)
    canvas._sync_scene_items()

    marker_item = canvas.io_marker_items.get(in_node.node_id)
    assert marker_item is not None
    assert marker_item.is_pulsing is False

    mqtt.message_received.emit(
        MqttMessage(
            timestamp="2026-12-06T00:00:00Z",
            direction="rx",
            topic=event_topic("iosimulator", "esp32_sim_01", "sector_1_all"),
            payload=json.dumps({"timestamp_ms": 999}),
        )
    )
    assert marker_item.is_pulsing is True

    # Global telemetry summary shows configured I/O & Sectors count
    engine.select_io_node(None)
    dock.refresh()
    assert "Configured I/O & Sectors: 2 markers" in dock.io_summary_label.text()
