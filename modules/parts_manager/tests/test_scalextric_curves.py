"""Verification tests for Scalextric C8529 (CF), category re-alignment, and R-tier naming."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import pytest

from modules.parts_manager.engine import PartsManagerEngine
from modules.parts_manager.geometry import Arc, geometry_from_dict
from modules.parts_manager.validator import validate_track_part
from modules.track_designer.models import PlacedPiece, compute_mated_transform
from modules.track_designer.placement import get_port_spec


def _make_engine(tmp_path: Path) -> PartsManagerEngine:
    engine = PartsManagerEngine(
        user_parts_dir=tmp_path / "user_parts",
        user_catalog_dir=tmp_path / "user_catalog",
    )
    engine.reload_catalog()
    return engine


def _load_part(engine: PartsManagerEngine, part_number: str) -> dict[str, Any]:
    part = engine.get_part(part_number)
    assert part is not None, f"Part {part_number!r} not found in bundled catalog"
    return part


def _chain_pieces(
    chain: list[tuple[dict[str, Any], str, str]],
) -> tuple[tuple[float, float], tuple[float, float], dict[str, tuple[float, float]]]:
    """Place a sequential chain of pieces anchored at (0, 0) and return final exit pose."""
    first_part, first_entry_id, first_exit_id = chain[0]
    first_entry = get_port_spec(first_part, first_entry_id)
    first_exit = get_port_spec(first_part, first_exit_id)
    assert first_entry is not None
    assert first_exit is not None

    pos0, rot0 = compute_mated_transform(
        local_port_pos=first_entry.position,
        local_port_normal=first_entry.normal,
        target_world_pos=(0.0, 0.0),
        target_world_normal=(0.0, 1.0),
        is_flipped=False,
    )
    prev_piece = PlacedPiece(
        instance_id="p0",
        part_number=first_part["part_number"],
        position=pos0,
        rotation_deg=rot0,
        is_flipped=False,
    )
    prev_exit = first_exit

    for idx, (part_def, entry_id, exit_id) in enumerate(chain[1:], start=1):
        entry_spec = get_port_spec(part_def, entry_id)
        exit_spec = get_port_spec(part_def, exit_id)
        assert entry_spec is not None
        assert exit_spec is not None

        pos, rot = compute_mated_transform(
            local_port_pos=entry_spec.position,
            local_port_normal=entry_spec.normal,
            target_world_pos=prev_piece.world_point(*prev_exit.position),
            target_world_normal=prev_piece.world_normal(*prev_exit.normal),
            is_flipped=False,
        )
        prev_piece = PlacedPiece(
            instance_id=f"p{idx}",
            part_number=part_def["part_number"],
            position=pos,
            rotation_deg=rot,
            is_flipped=False,
        )
        prev_exit = exit_spec

    exit_pos = prev_piece.world_point(*prev_exit.position)
    exit_normal = prev_piece.world_normal(*prev_exit.normal)
    exit_terminals = {
        str(term[0]): prev_piece.world_point(*term[2]) for term in prev_exit.terminals
    }
    return exit_pos, exit_normal, exit_terminals


def test_c8529_schema_and_concentric_geometry(tmp_path: Path) -> None:
    """C8529 (CF) loads, passes v2.5 validation, and has exact R2 90° concentric geometry."""
    engine = _make_engine(tmp_path)
    part = _load_part(engine, "C8529 (CF)")

    assert validate_track_part(part, allow_legacy=False) == []
    assert part["part_number"] == "C8529 (CF)"
    assert part["catalog_sku"] == "C8529"
    assert part["subvariant_code"] == "CF"
    assert part["system_id"] == "scalextric_sport_132"
    assert part["category"] == "Curve"
    assert part["name"] == "R2 Radius 2 Curve 90°"
    assert part["scales"] == ["1:32"]

    surface = part["surface"]
    assert surface["width_mm"] == pytest.approx(156.0)
    assert surface["sweep_angle_deg"] == pytest.approx(90.0)
    assert surface["length_mm"] == pytest.approx(458.67, abs=0.01)

    radii = [math.hypot(float(pt["x"]), float(pt["y"])) for pt in surface["boundary_polygon"]]
    assert min(radii) == pytest.approx(214.0, abs=1e-4)
    assert max(radii) == pytest.approx(370.0, abs=1e-4)

    ports = {p["port_id"]: p for p in part["ports"]}
    assert set(ports) == {"PORT_A", "PORT_B"}

    port_a = ports["PORT_A"]
    assert port_a["position"] == {"x": pytest.approx(292.0), "y": pytest.approx(0.0)}
    assert port_a["normal"] == {"dx": pytest.approx(0.0), "dy": pytest.approx(-1.0)}
    terms_a = {t["terminal_id"]: t["position"] for t in port_a["terminals"]}
    assert terms_a["PORT_A_L0"] == {"x": pytest.approx(253.0), "y": pytest.approx(0.0)}
    assert terms_a["PORT_A_L1"] == {"x": pytest.approx(331.0), "y": pytest.approx(0.0)}

    port_b = ports["PORT_B"]
    assert port_b["position"] == {"x": pytest.approx(0.0), "y": pytest.approx(292.0)}
    assert port_b["normal"] == {"dx": pytest.approx(-1.0), "dy": pytest.approx(0.0)}
    terms_b = {t["terminal_id"]: t["position"] for t in port_b["terminals"]}
    assert terms_b["PORT_B_L0"] == {"x": pytest.approx(0.0), "y": pytest.approx(253.0)}
    assert terms_b["PORT_B_L1"] == {"x": pytest.approx(0.0), "y": pytest.approx(331.0)}

    slots = {s["slot_id"]: s for s in part["slots"]}
    inner_geom = geometry_from_dict(slots["SLOT_INNER"]["geometry"])
    outer_geom = geometry_from_dict(slots["SLOT_OUTER"]["geometry"])
    assert isinstance(inner_geom, Arc)
    assert isinstance(outer_geom, Arc)
    assert inner_geom.radius == pytest.approx(253.0)
    assert outer_geom.radius == pytest.approx(331.0)
    assert inner_geom.length_mm() == pytest.approx(253.0 * math.pi / 2.0, abs=0.01)
    assert outer_geom.length_mm() == pytest.approx(331.0 * math.pi / 2.0, abs=0.01)


def test_c8529_matches_two_cascaded_c8206_pieces(tmp_path: Path) -> None:
    """One 90° C8529 (CF) matches the exact end pose and terminal positions of two 45° C8206 (C)."""
    engine = _make_engine(tmp_path)
    c8529 = _load_part(engine, "C8529 (CF)")
    c8206 = _load_part(engine, "C8206 (C)")

    pos_single, nrm_single, terms_single = _chain_pieces([(c8529, "PORT_A", "PORT_B")])
    pos_double, nrm_double, terms_double = _chain_pieces(
        [(c8206, "PORT_A", "PORT_B"), (c8206, "PORT_A", "PORT_B")]
    )

    assert pos_single[0] == pytest.approx(pos_double[0], abs=1e-4)
    assert pos_single[1] == pytest.approx(pos_double[1], abs=1e-4)
    assert nrm_single[0] == pytest.approx(nrm_double[0], abs=1e-5)
    assert nrm_single[1] == pytest.approx(nrm_double[1], abs=1e-5)
    for term_id in ("PORT_B_L0", "PORT_B_L1"):
        assert terms_single[term_id][0] == pytest.approx(terms_double[term_id][0], abs=1e-4)
        assert terms_single[term_id][1] == pytest.approx(terms_double[term_id][1], abs=1e-4)


def test_single_lane_category_realignment(tmp_path: Path) -> None:
    """C7017 belongs to 'Curve' and C7016 (CC) belongs to 'Straight'."""
    engine = _make_engine(tmp_path)
    c7017 = _load_part(engine, "C7017")
    c7016 = _load_part(engine, "C7016 (CC)")

    assert c7017["category"] == "Curve"
    assert c7016["category"] == "Straight"


def test_all_scalextric_curved_parts_start_with_radius_prefix(tmp_path: Path) -> None:
    """Every slotted Scalextric curved track piece name starts with canonical R1..R4 prefix."""
    engine = _make_engine(tmp_path)
    curved_parts = [
        part
        for part in engine.get_catalog()
        if part.get("system_id") == "scalextric_sport_132"
        and part.get("surface", {}).get("sweep_angle_deg") is not None
        and len(part.get("slots", [])) > 0
    ]
    assert len(curved_parts) == 11

    prefix_re = re.compile(r"^R[1-4]\b")
    for part in curved_parts:
        name = str(part.get("name", ""))
        assert prefix_re.match(name), (
            f"Scalextric curved part {part['part_number']!r} name {name!r} "
            "does not start with canonical R1..R4 prefix"
        )
