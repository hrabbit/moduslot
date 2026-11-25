"""Cross-layer referential integrity and geometric invariant validator."""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Set, Tuple

from slotcar_engine.core.primitives import CompositeGeometry, Line, Point2D
from slotcar_engine.core.schema import ConnectionPort, SlotTerminal, TrackPart, TrackSet
from slotcar_engine.core.versioning import SchemaVersion


class ValidationError(Exception):
    """Base exception for TrackPart validation failures."""


class SchemaError(ValidationError):
    """Raised when structural schema or version requirements are violated."""


class TopologyError(ValidationError):
    """Raised when Layer 2 <-> Layer 3 referential integrity fails."""


class InteractionError(ValidationError):
    """Raised when Layer 4 <-> Layer 3/4 referential integrity fails."""


class GeometryError(ValidationError):
    """Raised when C0/C1 continuity or boundary containment invariants fail."""


def _point_to_segment_distance(p: Point2D, a: Point2D, b: Point2D) -> float:
    """Minimum Euclidean distance from point p to line segment ab."""
    abx = b.x - a.x
    aby = b.y - a.y
    apx = p.x - a.x
    apy = p.y - a.y
    ab_len_sq = abx * abx + aby * aby
    if ab_len_sq == 0.0:
        return math.hypot(apx, apy)
    t = max(0.0, min(1.0, (apx * abx + apy * aby) / ab_len_sq))
    proj_x = a.x + t * abx
    proj_y = a.y + t * aby
    return math.hypot(p.x - proj_x, p.y - proj_y)


def point_in_or_on_polygon(
    point: Point2D,
    polygon: List[Point2D],
    edge_tolerance_mm: float = 1e-3,
) -> bool:
    """Return True if point lies strictly inside or within edge_tolerance_mm of polygon boundary."""
    n = len(polygon)
    if n < 3:
        return False

    # First check boundary edge proximity
    for i in range(n):
        a = polygon[i]
        b = polygon[(i + 1) % n]
        if _point_to_segment_distance(point, a, b) <= edge_tolerance_mm:
            return True

    # Ray-casting algorithm for interior check
    inside = False
    px, py = point.x, point.y
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i].x, polygon[i].y
        xj, yj = polygon[j].x, polygon[j].y
        intersects = ((yi > py) != (yj > py)) and (
            px < (xj - xi) * (py - yi) / (yj - yi) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


class TrackPartValidator:
    """Validates a TrackPart across all four layers and mathematical invariants."""

    def __init__(
        self,
        pos_tolerance_mm: float = 1e-4,
        tangent_dot_tolerance: float = 1e-3,
        boundary_tolerance_mm: float = 1e-2,
        containment_samples: int = 65,
    ) -> None:
        self.pos_tolerance_mm = pos_tolerance_mm
        self.tangent_dot_tolerance = tangent_dot_tolerance
        self.boundary_tolerance_mm = boundary_tolerance_mm
        self.containment_samples = containment_samples

    def validate_schema(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        errors = part.validate()
        try:
            SchemaVersion.parse(part.schema_version)
        except ValueError as exc:
            errors.append(str(exc))
        if errors and raise_on_error:
            raise SchemaError(f"[{part.part_number}] Schema validation failed:\n- " + "\n- ".join(errors))
        return errors

    def validate_topology(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        """Validate Layer 2 <-> Layer 3 referential integrity and duplicate IDs."""
        errors: List[str] = []

        seen_ports: Set[str] = set()
        terminal_map: Dict[str, Tuple[SlotTerminal, ConnectionPort]] = {}
        for port in part.ports:
            if port.port_id in seen_ports:
                errors.append(f"Duplicate port_id: '{port.port_id}'.")
            seen_ports.add(port.port_id)
            for term in port.terminals:
                if term.terminal_id in terminal_map:
                    errors.append(f"Duplicate terminal_id: '{term.terminal_id}'.")
                terminal_map[term.terminal_id] = (term, port)

        seen_slots: Set[str] = set()
        referenced_terminals: Set[str] = set()
        for slot in part.slots:
            if slot.slot_id in seen_slots:
                errors.append(f"Duplicate slot_id: '{slot.slot_id}'.")
            seen_slots.add(slot.slot_id)

            if slot.start_terminal_id not in terminal_map:
                errors.append(
                    f"Slot '{slot.slot_id}' references unknown start_terminal_id '{slot.start_terminal_id}'."
                )
            else:
                referenced_terminals.add(slot.start_terminal_id)

            if slot.end_terminal_id not in terminal_map:
                errors.append(
                    f"Slot '{slot.slot_id}' references unknown end_terminal_id '{slot.end_terminal_id}'."
                )
            else:
                referenced_terminals.add(slot.end_terminal_id)

        orphaned = sorted(set(terminal_map.keys()) - referenced_terminals)
        for orphan_id in orphaned:
            errors.append(f"Orphaned terminal_id '{orphan_id}' is not connected to any Layer 3 slot.")

        if errors and raise_on_error:
            raise TopologyError(
                f"[{part.part_number}] Topology validation failed:\n- " + "\n- ".join(errors)
            )
        return errors

    def validate_interaction(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        """Validate Layer 4 sensors and switches against Layer 3 slots and each other."""
        errors: List[str] = []
        slot_ids = {s.slot_id for s in part.slots}

        sensor_ids: Set[str] = set()
        for sensor in part.interaction.sensors:
            if sensor.sensor_id in sensor_ids:
                errors.append(f"Duplicate sensor_id: '{sensor.sensor_id}'.")
            sensor_ids.add(sensor.sensor_id)
            if sensor.monitored_slot_id not in slot_ids:
                errors.append(
                    f"Sensor '{sensor.sensor_id}' references unknown monitored_slot_id '{sensor.monitored_slot_id}'."
                )

        switch_ids: Set[str] = set()
        for switch in part.interaction.switches:
            if switch.switch_id in switch_ids:
                errors.append(f"Duplicate switch_id: '{switch.switch_id}'.")
            switch_ids.add(switch.switch_id)

            if switch.default_slot_id not in slot_ids:
                errors.append(
                    f"Switch '{switch.switch_id}' references unknown default_slot_id '{switch.default_slot_id}'."
                )

            if switch.trigger_sensor_id is not None and switch.trigger_sensor_id not in sensor_ids:
                errors.append(
                    f"Switch '{switch.switch_id}' references unknown trigger_sensor_id '{switch.trigger_sensor_id}'."
                )

            branch_slot_ids: Set[str] = set()
            for branch in switch.branches:
                if branch.active_slot_id not in slot_ids:
                    errors.append(
                        f"Switch '{switch.switch_id}' branch '{branch.state_name}' references "
                        f"unknown active_slot_id '{branch.active_slot_id}'."
                    )
                branch_slot_ids.add(branch.active_slot_id)

            if switch.default_slot_id not in branch_slot_ids:
                errors.append(
                    f"Switch '{switch.switch_id}' default_slot_id '{switch.default_slot_id}' "
                    "is not listed among its routing branches."
                )

        if errors and raise_on_error:
            raise InteractionError(
                f"[{part.part_number}] Interaction validation failed:\n- " + "\n- ".join(errors)
            )
        return errors

    def validate_causality(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        """Validate mechanical causality: y_sensor < y_flipper <= y_diverge for active switches."""
        errors: List[str] = []
        sensor_map = {s.sensor_id: s for s in part.interaction.sensors}
        slot_map = {s.slot_id: s for s in part.slots}

        for sw in part.interaction.switches:
            if sw.trigger_sensor_id is not None and sw.trigger_sensor_id in sensor_map:
                sensor = sensor_map[sw.trigger_sensor_id]
                if not (sensor.position.y < sw.pivot_position.y):
                    errors.append(
                        f"Causality violation on switch '{sw.switch_id}': "
                        f"sensor '{sensor.sensor_id}' (y={sensor.position.y:.2f} mm) must strictly "
                        f"precede flipper pivot (y={sw.pivot_position.y:.2f} mm)."
                    )
                for br in sw.branches:
                    if br.active_slot_id == sw.default_slot_id or br.active_slot_id not in slot_map:
                        continue
                    branch_slot = slot_map[br.active_slot_id]
                    if isinstance(branch_slot.geometry, CompositeGeometry) and isinstance(
                        branch_slot.geometry.segments[0], Line
                    ):
                        diverge_pt = branch_slot.geometry.segments[0].point_at(1.0)
                        if diverge_pt.y + 1e-4 < sw.pivot_position.y:
                            errors.append(
                                f"Causality violation on switch '{sw.switch_id}' branch '{br.active_slot_id}': "
                                f"divergence point (y={diverge_pt.y:.2f} mm) precedes flipper pivot "
                                f"(y={sw.pivot_position.y:.2f} mm)."
                            )

        if errors and raise_on_error:
            raise InteractionError(
                f"[{part.part_number}] Mechanical causality validation failed:\n- " + "\n- ".join(errors)
            )
        return errors

    def validate_geometry(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        """Validate C0 endpoint matching, C1 tangent alignment, and polygon containment."""
        errors: List[str] = []

        terminal_map: Dict[str, Tuple[SlotTerminal, ConnectionPort]] = {}
        for port in part.ports:
            for term in port.terminals:
                terminal_map[term.terminal_id] = (term, port)

        polygon = part.surface.boundary_polygon

        for slot in part.slots:
            if slot.start_terminal_id in terminal_map:
                start_term, start_port = terminal_map[slot.start_terminal_id]
                p0 = slot.geometry.point_at(0.0)
                dist0 = p0.distance_to(start_term.position)
                if dist0 > self.pos_tolerance_mm:
                    errors.append(
                        f"Slot '{slot.slot_id}' C0 start mismatch: "
                        f"P(0.0)={p0} vs terminal '{start_term.terminal_id}'={start_term.position} "
                        f"(delta={dist0:.6f} mm > {self.pos_tolerance_mm} mm)."
                    )
                t0 = slot.geometry.tangent_at(0.0)
                dot0 = abs(t0.dot(start_port.normal.normalized()))
                if abs(dot0 - 1.0) > self.tangent_dot_tolerance:
                    errors.append(
                        f"Slot '{slot.slot_id}' C1 start tangent misalignment at port '{start_port.port_id}': "
                        f"|T(0.0)·N| = {dot0:.6f} (expected 1.0 ± {self.tangent_dot_tolerance})."
                    )

            if slot.end_terminal_id in terminal_map:
                end_term, end_port = terminal_map[slot.end_terminal_id]
                p1 = slot.geometry.point_at(1.0)
                dist1 = p1.distance_to(end_term.position)
                if dist1 > self.pos_tolerance_mm:
                    errors.append(
                        f"Slot '{slot.slot_id}' C0 end mismatch: "
                        f"P(1.0)={p1} vs terminal '{end_term.terminal_id}'={end_term.position} "
                        f"(delta={dist1:.6f} mm > {self.pos_tolerance_mm} mm)."
                    )
                t1 = slot.geometry.tangent_at(1.0)
                dot1 = abs(t1.dot(end_port.normal.normalized()))
                if abs(dot1 - 1.0) > self.tangent_dot_tolerance:
                    errors.append(
                        f"Slot '{slot.slot_id}' C1 end tangent misalignment at port '{end_port.port_id}': "
                        f"|T(1.0)·N| = {dot1:.6f} (expected 1.0 ± {self.tangent_dot_tolerance})."
                    )

            # Bounding polygon containment check
            for idx, pt in enumerate(slot.geometry.sample_points(self.containment_samples)):
                if not point_in_or_on_polygon(pt, polygon, self.boundary_tolerance_mm):
                    t_val = idx / (self.containment_samples - 1)
                    errors.append(
                        f"Slot '{slot.slot_id}' clips outside surface.boundary_polygon at t={t_val:.3f} ({pt})."
                    )
                    break

        if errors and raise_on_error:
            raise GeometryError(
                f"[{part.part_number}] Geometry validation failed:\n- " + "\n- ".join(errors)
            )
        return errors

    def validate_directionality(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        """Validate that active turnouts and one-way merges strictly declare entry/exit directions (never 'both')."""
        errors: List[str] = []
        is_directional = bool(part.interaction.switches) or any(
            not slot.bidirectional for slot in part.slots
        )
        if is_directional:
            for port in part.ports:
                if port.direction == "both":
                    errors.append(
                        f"Directional part '{part.part_number}' port '{port.port_id}' must declare "
                        f"direction='entry' or 'exit' (never 'both' on active turnouts or one-way merges)."
                    )
        if errors and raise_on_error:
            raise TopologyError(
                f"[{part.part_number}] Directionality validation failed:\n- " + "\n- ".join(errors)
            )
        return errors

    def validate_all(self, part: TrackPart, raise_on_error: bool = True) -> List[str]:
        """Run full schema, topology, directionality, interaction, and geometric validation."""
        errors: List[str] = []
        errors.extend(self.validate_schema(part, raise_on_error=raise_on_error))
        errors.extend(self.validate_topology(part, raise_on_error=raise_on_error))
        errors.extend(self.validate_directionality(part, raise_on_error=raise_on_error))
        errors.extend(self.validate_interaction(part, raise_on_error=raise_on_error))
        errors.extend(self.validate_causality(part, raise_on_error=raise_on_error))
        errors.extend(self.validate_geometry(part, raise_on_error=raise_on_error))
        return errors


def validate_port_compatibility(
    port_a: ConnectionPort,
    port_b: ConnectionPort,
    raise_on_error: bool = True,
) -> List[str]:
    """Validate mechanical latch_type and traffic direction compatibility between two mating ports."""
    errors: List[str] = []
    if not port_a.can_mate_with(port_b):
        errors.append(
            f"Incompatible latch_type between '{port_a.port_id}' ({port_a.latch_type!r}) "
            f"and '{port_b.port_id}' ({port_b.latch_type!r})."
        )
    if (port_a.direction, port_b.direction) in (("entry", "entry"), ("exit", "exit")):
        errors.append(
            f"Incompatible traffic direction between '{port_a.port_id}' ({port_a.direction!r}) "
            f"and '{port_b.port_id}' ({port_b.direction!r})."
        )
    if errors and raise_on_error:
        raise TopologyError("Port compatibility validation failed:\n- " + "\n- ".join(errors))
    return errors


class TrackSetValidator:
    """Validates Tier 3 TrackSet metadata, BOM referential integrity, and layout connections."""

    def validate_set(
        self,
        track_set: TrackSet,
        known_parts: Iterable[TrackPart],
        raise_on_error: bool = True,
    ) -> List[str]:
        errors: List[str] = []
        errors.extend(track_set.validate())

        part_map: Dict[str, TrackPart] = {p.part_number: p for p in known_parts}
        for item in track_set.inventory:
            if item.part_number not in part_map:
                errors.append(
                    f"TrackSet '{track_set.set_number}' BOM references unknown part_number '{item.part_number}'."
                )

        for layout in track_set.layouts:
            prev_exit_port: ConnectionPort | None = None
            for idx, conn in enumerate(layout.connections):
                part = part_map.get(conn.part_number)
                if part is None:
                    errors.append(
                        f"TrackSet '{track_set.set_number}' layout '{layout.name}' connection[{idx}] "
                        f"references unknown part_number '{conn.part_number}'."
                    )
                    prev_exit_port = None
                    continue
                port_map = {p.port_id: p for p in part.ports}
                if conn.entry_port_id not in port_map:
                    errors.append(
                        f"TrackSet '{track_set.set_number}' layout '{layout.name}' connection[{idx}] "
                        f"part '{conn.part_number}' missing entry_port_id '{conn.entry_port_id}'."
                    )
                if conn.exit_port_id not in port_map:
                    errors.append(
                        f"TrackSet '{track_set.set_number}' layout '{layout.name}' connection[{idx}] "
                        f"part '{conn.part_number}' missing exit_port_id '{conn.exit_port_id}'."
                    )
                if prev_exit_port is not None and conn.entry_port_id in port_map:
                    errors.extend(
                        validate_port_compatibility(
                            prev_exit_port,
                            port_map[conn.entry_port_id],
                            raise_on_error=False,
                        )
                    )
                prev_exit_port = port_map.get(conn.exit_port_id)

        if errors and raise_on_error:
            raise TopologyError(
                f"[{track_set.set_number}] TrackSet BOM validation failed:\n- " + "\n- ".join(errors)
            )
        return errors
