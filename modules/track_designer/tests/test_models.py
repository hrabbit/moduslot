"""Unit tests for PlacedPiece, transform math, and TrackCircuitGraph."""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QPointF

from modules.track_designer.models import (
    PlacedPiece,
    TrackCircuitGraph,
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
)


def _sample_straight_part() -> dict:
    return {
        "part_number": "20509",
        "name": "Standard Straight 345mm",
        "brand_id": "carrera",
        "system_id": "carrera_standard_124_132",
        "ports": [
            {
                "port_id": "PORT_A",
                "position": {"x": 99.0, "y": 0.0},
                "normal": {"dx": 0.0, "dy": -1.0},
            },
            {
                "port_id": "PORT_B",
                "position": {"x": 99.0, "y": 345.0},
                "normal": {"dx": 0.0, "dy": 1.0},
            },
        ],
    }


def test_placed_piece_instantiation_and_serialization_round_trip() -> None:
    """PlacedPiece normalizes QPointF/angles and round-trips through dict."""
    piece = PlacedPiece(
        instance_id="piece_1",
        part_number="20509",
        system_id="carrera_standard_124_132",
        brand_id="carrera",
        position=QPointF(100.0, -50.0),
        rotation_deg=450.0,
        is_flipped=True,
        z_index=2,
        connected_ports={"PORT_A": ("piece_0", "PORT_B")},
    )
    assert piece.position == (100.0, -50.0)
    assert piece.qpoint == QPointF(100.0, -50.0)
    assert piece.rotation_deg == pytest.approx(90.0)
    assert piece.is_flipped is True
    assert piece.z_index == 2

    raw = piece.to_dict()
    restored = PlacedPiece.from_dict(raw)
    assert restored.instance_id == "piece_1"
    assert restored.part_number == "20509"
    assert restored.system_id == "carrera_standard_124_132"
    assert restored.brand_id == "carrera"
    assert restored.position == (100.0, -50.0)
    assert restored.rotation_deg == pytest.approx(90.0)
    assert restored.is_flipped is True
    assert restored.z_index == 2
    assert restored.connected_ports == {"PORT_A": ("piece_0", "PORT_B")}

    # Dict-formatted position fallback
    from_dict_pos = PlacedPiece.from_dict({"part_number": "20509", "position": {"x": 5, "y": 10}})
    assert from_dict_pos.position == (5.0, 10.0)

    # Invalid position fallback
    bad_pos = PlacedPiece.from_dict({"part_number": "20509", "position": "bad"})
    assert bad_pos.position == (0.0, 0.0)


def test_compute_mated_transform_aligns_position_and_anti_parallel_normal() -> None:
    """Mating a local port to a world port aligns position and opposes normals."""
    pos, rot = compute_mated_transform(
        local_port_pos=(99.0, 0.0),
        local_port_normal=(0.0, -1.0),
        target_world_pos=(99.0, 345.0),
        target_world_normal=(0.0, 1.0),
        is_flipped=False,
    )
    wx, wy = transform_local_point(99.0, 0.0, pos[0], pos[1], rot, is_flipped=False)
    wnx, wny = transform_local_normal(0.0, -1.0, rot, is_flipped=False)

    assert wx == pytest.approx(99.0, abs=1e-6)
    assert wy == pytest.approx(345.0, abs=1e-6)
    assert wnx == pytest.approx(0.0, abs=1e-6)
    assert wny == pytest.approx(-1.0, abs=1e-6)

    # Flipped curve mating
    pos_f, rot_f = compute_mated_transform(
        local_port_pos=(299.0, 0.0),
        local_port_normal=(0.0, -1.0),
        target_world_pos=(150.0, 260.0),
        target_world_normal=(-math.sqrt(3) / 2, 0.5),
        is_flipped=True,
    )
    wx_f, wy_f = transform_local_point(299.0, 0.0, pos_f[0], pos_f[1], rot_f, is_flipped=True)
    wnx_f, wny_f = transform_local_normal(0.0, -1.0, rot_f, is_flipped=True)
    assert wx_f == pytest.approx(150.0, abs=1e-6)
    assert wy_f == pytest.approx(260.0, abs=1e-6)
    assert wnx_f == pytest.approx(math.sqrt(3) / 2, abs=1e-6)
    assert wny_f == pytest.approx(-0.5, abs=1e-6)


def test_track_circuit_graph_crud_connections_islands_and_serialization() -> None:
    """TrackCircuitGraph manages pieces, reciprocal port connections, open ports, and islands."""
    graph = TrackCircuitGraph()
    p1 = PlacedPiece(instance_id=graph.next_instance_id(), part_number="20509", z_index=1)
    p2 = PlacedPiece(instance_id=graph.next_instance_id(), part_number="20509", z_index=0)
    p3 = PlacedPiece(instance_id=graph.next_instance_id(), part_number="20509", z_index=2)

    graph.add_piece(p1)
    graph.add_piece(p2)
    graph.add_piece(p3)
    assert len(graph) == 3
    assert [p.instance_id for p in graph.all_pieces()] == [
        p2.instance_id,
        p1.instance_id,
        p3.instance_id,
    ]
    assert graph.get_piece(p1.instance_id) is p1

    # Connect p1 -> p2; p3 remains a separate island
    assert graph.connect_ports(p1.instance_id, "PORT_B", p2.instance_id, "PORT_A") is True
    assert graph.connect_ports(p1.instance_id, "PORT_A", p1.instance_id, "PORT_B") is False
    assert graph.connect_ports("missing", "PORT_A", p2.instance_id, "PORT_B") is False

    part_def = _sample_straight_part()
    open_p1 = graph.get_open_ports(p1.instance_id, part_def)
    assert [op.port_id for op in open_p1] == ["PORT_A"]
    all_open = graph.get_all_open_ports(lambda _pn: part_def)
    assert len(all_open) == 4  # p1:A, p2:B, p3:A, p3:B

    islands = graph.get_islands()
    assert len(islands) == 2
    assert set(graph.traverse_island(p1.instance_id)) == {p1.instance_id, p2.instance_id}
    assert graph.traverse_island("unknown") == []

    # Round-trip graph serialization
    restored = TrackCircuitGraph.from_dict(graph.to_dict())
    assert len(restored) == 3
    assert restored.get_piece(p1.instance_id) is not None
    assert restored.get_piece(p1.instance_id).connected_ports["PORT_B"] == (
        p2.instance_id,
        "PORT_A",
    )

    # Disconnect and remove cleans reciprocal entries
    assert graph.disconnect_port(p1.instance_id, "PORT_B") is True
    assert graph.disconnect_port(p1.instance_id, "PORT_B") is False
    assert "PORT_A" not in p2.connected_ports

    graph.connect_ports(p1.instance_id, "PORT_B", p2.instance_id, "PORT_A")
    assert graph.remove_piece(p1.instance_id) is p1
    assert graph.remove_piece("missing") is None
    assert "PORT_A" not in p2.connected_ports

    graph.clear()
    assert len(graph) == 0
