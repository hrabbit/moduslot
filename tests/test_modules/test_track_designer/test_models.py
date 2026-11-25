"""Unit tests for Track Designer piece definitions, geometry, and CircuitGraph."""

from __future__ import annotations

import math

import pytest

from modules.track_designer.models import (
    CircuitGraph,
    PlacedPiece,
    TrackBrand,
    TrackPieceType,
    angular_difference_deg,
    get_piece_catalog,
    get_piece_definition,
    normalize_angle_deg,
)


def _build_closed_oval_graph(connect_closing_seam: bool = True) -> CircuitGraph:
    """Build a standard 2-straight + 8-R1-45° oval circuit."""
    graph = CircuitGraph()
    sequence = [
        TrackPieceType.STRAIGHT_STANDARD,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.STRAIGHT_STANDARD,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
        TrackPieceType.CURVE_R1_45,
    ]
    x, y, angle = 0.0, 0.0, 0.0
    ids: list[str] = []
    for idx, piece_type in enumerate(sequence):
        piece_id = f"p{idx}"
        piece = PlacedPiece(piece_id=piece_id, piece_type=piece_type, x=x, y=y, angle=angle)
        graph.add_piece(piece)
        ids.append(piece_id)
        if idx > 0:
            graph.connect(ids[idx - 1], 1, piece_id, 0)
        end_pose = piece.get_port_pose(1)
        x, y, angle = end_pose.x, end_pose.y, end_pose.travel_angle_deg

    if connect_closing_seam:
        graph.connect(ids[-1], 1, ids[0], 0)
    return graph


def test_angle_helpers() -> None:
    assert normalize_angle_deg(-90.0) == 270.0
    assert normalize_angle_deg(450.0) == 90.0
    assert angular_difference_deg(350.0, 10.0) == 20.0
    assert angular_difference_deg(0.0, 180.0) == 180.0


def test_piece_catalogs_and_lane_lengths() -> None:
    for brand in TrackBrand:
        catalog = get_piece_catalog(brand)
        assert set(catalog.keys()) == set(TrackPieceType)

    straight = get_piece_definition(TrackPieceType.STRAIGHT_STANDARD, TrackBrand.CARRERA)
    assert not straight.is_curved
    assert straight.lane_length_mm(0) == 345.0
    assert straight.lane_length_mm(1) == 345.0
    assert straight.end_pose_local() == (345.0, 0.0, 0.0)

    crossover = get_piece_definition(TrackPieceType.CROSSOVER, TrackBrand.CARRERA)
    assert crossover.lane_length_mm(0) == pytest.approx(math.hypot(345.0, 99.0))

    curve = get_piece_definition(TrackPieceType.CURVE_R1_45, TrackBrand.CARRERA)
    assert curve.is_curved
    # Lane 0 is outer (radius + 49.5); Lane 1 is inner (radius - 49.5)
    assert curve.lane_length_mm(0) > curve.lane_length_mm(1)

    with pytest.raises(ValueError, match="Invalid lane_index"):
        straight.lane_offset_mm(2)


def test_placed_piece_ports_bbox_and_serialization() -> None:
    piece = PlacedPiece(
        piece_id="s1",
        piece_type=TrackPieceType.STRAIGHT_STANDARD,
        x=100.0,
        y=50.0,
        angle=90.0,
    )
    port0 = piece.get_port_pose(0)
    port1 = piece.get_port_pose(1)
    assert (port0.x, port0.y, port0.outward_angle_deg) == (100.0, 50.0, 270.0)
    assert port1.x == pytest.approx(100.0, abs=1e-4)
    assert port1.y == pytest.approx(395.0, abs=1e-4)
    assert port1.outward_angle_deg == pytest.approx(90.0, abs=1e-4)

    with pytest.raises(ValueError, match="Invalid port index"):
        piece.get_port_pose(2)

    min_x, min_y, max_x, max_y = piece.bounding_box()
    assert min_x < 100.0 < max_x
    assert min_y == pytest.approx(50.0, abs=1e-4)
    assert max_y == pytest.approx(395.0, abs=1e-4)

    restored = PlacedPiece.from_dict(piece.to_dict())
    assert restored.piece_id == "s1"
    assert restored.piece_type == TrackPieceType.STRAIGHT_STANDARD
    assert restored.angle == 90.0


def test_circuit_graph_connections_and_removal() -> None:
    graph = CircuitGraph()
    p1 = PlacedPiece("p1", TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0)
    p2 = PlacedPiece("p2", TrackPieceType.STRAIGHT_SHORT, 345.0, 0.0, 0.0)
    graph.add_piece(p1)
    graph.add_piece(p2)

    assert not graph.connect("p1", 0, "p1", 1)
    assert not graph.connect("p1", 2, "p2", 0)
    assert not graph.connect("p1", 1, "missing", 0)
    assert graph.connect("p1", 1, "p2", 0)
    assert p1.connections[1] == ("p2", 0)
    assert p2.connections[0] == ("p1", 1)
    assert len(graph.get_open_ports()) == 2

    assert graph.disconnect("p1", 1)
    assert not graph.disconnect("p1", 1)
    assert len(graph.get_open_ports()) == 4

    assert graph.connect("p1", 1, "p2", 0)
    assert graph.remove_piece("p1")
    assert not graph.remove_piece("p1")
    assert p2.connections == {}


def test_loop_closure_closed_oval_both_connected_and_touching() -> None:
    connected_oval = _build_closed_oval_graph(connect_closing_seam=True)
    is_closed, gap, angle_gap, warnings = connected_oval.calculate_loop_closure()
    assert is_closed is True
    assert gap == pytest.approx(0.0, abs=0.1)
    assert angle_gap == pytest.approx(0.0, abs=0.1)
    assert warnings == []

    # Open seam physically touching within tolerance also validates as closed loop
    touching_oval = _build_closed_oval_graph(connect_closing_seam=False)
    is_closed2, gap2, angle_gap2, warnings2 = touching_oval.calculate_loop_closure()
    assert is_closed2 is True
    assert gap2 == pytest.approx(0.0, abs=0.1)
    assert angle_gap2 == pytest.approx(0.0, abs=0.1)
    assert warnings2 == []

    lane_lengths = connected_oval.calculate_lane_lengths()
    assert lane_lengths[1] > 0.0
    assert lane_lengths[2] > 0.0
    assert lane_lengths[1] > lane_lengths[2]

    bbox = connected_oval.calculate_bounding_box()
    assert bbox[2] > bbox[0]
    assert bbox[3] > bbox[1]


def test_loop_closure_edge_cases_and_warnings() -> None:
    empty = CircuitGraph()
    is_closed, gap, angle_gap, warnings = empty.calculate_loop_closure()
    assert not is_closed
    assert gap == 0.0
    assert angle_gap == 0.0
    assert warnings == ["Circuit has no track pieces."]
    assert empty.calculate_lane_lengths() == {1: 0.0, 2: 0.0}
    assert empty.calculate_bounding_box() == (0.0, 0.0, 0.0, 0.0)

    # Single open straight piece
    single = CircuitGraph()
    single.add_piece(PlacedPiece("s1", TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0))
    is_closed, gap, _, warnings = single.calculate_loop_closure()
    assert not is_closed
    assert gap == pytest.approx(345.0, abs=0.1)
    assert any("Open loop gap" in w for w in warnings)

    # Disconnected segments
    disconnected = CircuitGraph()
    disconnected.add_piece(PlacedPiece("a", TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0))
    disconnected.add_piece(PlacedPiece("b", TrackPieceType.STRAIGHT_STANDARD, 1000.0, 0.0, 0.0))
    is_closed, gap, _, warnings = disconnected.calculate_loop_closure()
    assert not is_closed
    assert gap > 0.0
    assert any("disconnected segments" in w for w in warnings)
    assert any("unconnected terminal ports" in w for w in warnings)

    # Manually connected misaligned seam
    misaligned = CircuitGraph()
    misaligned.add_piece(PlacedPiece("a", TrackPieceType.STRAIGHT_STANDARD, 0.0, 0.0, 0.0))
    misaligned.add_piece(PlacedPiece("b", TrackPieceType.STRAIGHT_STANDARD, 500.0, 0.0, 45.0))
    misaligned.connect("a", 0, "b", 0)
    misaligned.connect("a", 1, "b", 1)
    is_closed, gap, _, warnings = misaligned.calculate_loop_closure()
    assert not is_closed
    assert gap > 15.0
    assert any("misalignment" in w for w in warnings)


def test_circuit_graph_roundtrip_and_validation_errors() -> None:
    oval = _build_closed_oval_graph(connect_closing_seam=True)
    raw = oval.to_dict()
    restored = CircuitGraph.from_dict(raw)
    assert len(restored) == len(oval)
    assert restored.calculate_loop_closure()[0] is True

    # Dangling connections are pruned cleanly
    raw["pieces"][0]["connections"]["0"] = ["nonexistent", 1]
    pruned = CircuitGraph.from_dict(raw)
    pruned_p0 = pruned.get_piece("p0")
    assert pruned_p0 is not None
    assert 0 not in pruned_p0.connections

    with pytest.raises(ValueError, match="must be a list"):
        CircuitGraph.from_dict({"pieces": "invalid"})

    with pytest.raises(ValueError, match="must be a JSON object"):
        CircuitGraph.from_dict({"pieces": ["invalid"]})
