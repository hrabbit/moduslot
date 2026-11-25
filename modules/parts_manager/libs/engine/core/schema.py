"""Decoupled Four-Layer Schema for Universal Slot Car Track Parts.

Layer 1: Surface & Boundary (PartSurface, SurfaceFinish)
Layer 2: Connection Ports (ConnectionPort, SlotTerminal)
Layer 3: Procedural Slots (SlotTrack, SlotProfile, SlotGeometry)
Layer 4: Interaction & Logic (InteractionLayer, TrackSwitch, SwitchBranch, TrackSensor)
Root Entity: TrackPart
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any, Dict, List, Optional

from slotcar_engine.core.primitives import (
    Point2D,
    SlotGeometry,
    Vector2D,
    geometry_from_dict,
)
from slotcar_engine.core.versioning import CURRENT_SCHEMA_VERSION, SchemaVersion


def _require_fields(data: Dict[str, Any], required: List[str], context: str) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"{context}: expected object/dict, got {type(data).__name__}")
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"{context}: missing required field(s): {', '.join(missing)}")


# ---------------------------------------------------------------------------
# Layer 1: Surface & Boundary
# ---------------------------------------------------------------------------


@dataclass
class SurfaceFinish:
    """Visual and tactile finish of the roadbed surface."""

    material: str = "ABS-Polymer"
    color_hex: str = "#1E222A"
    texture: str = "textured_asphalt"
    grip_coefficient: float = 0.85

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.material.strip():
            errors.append("surface.finish.material must be non-empty.")
        if not self.color_hex.startswith("#") or len(self.color_hex) not in (4, 7):
            errors.append(f"surface.finish.color_hex '{self.color_hex}' is not a valid hex color.")
        if self.grip_coefficient <= 0.0:
            errors.append(f"surface.finish.grip_coefficient must be > 0, got {self.grip_coefficient}.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "material": self.material,
            "color_hex": self.color_hex,
            "texture": self.texture,
            "grip_coefficient": float(self.grip_coefficient),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SurfaceFinish:
        _require_fields(data, ["material", "color_hex", "texture"], "surface.finish")
        return cls(
            material=str(data["material"]),
            color_hex=str(data["color_hex"]),
            texture=str(data["texture"]),
            grip_coefficient=float(data.get("grip_coefficient", 0.85)),
        )


@dataclass
class PartSurface:
    """Layer 1: Physical roadbed polygon, footprint dimensions, and surface finish."""

    boundary_polygon: List[Point2D]
    width_mm: float
    length_mm: float
    thickness_mm: float = 8.0
    sweep_angle_deg: Optional[float] = None
    finish: SurfaceFinish = field(default_factory=SurfaceFinish)

    def validate(self) -> List[str]:
        errors: List[str] = []
        if len(self.boundary_polygon) < 3:
            errors.append(
                f"surface.boundary_polygon must contain at least 3 vertices, got {len(self.boundary_polygon)}."
            )
        if self.width_mm <= 0.0:
            errors.append(f"surface.width_mm must be > 0, got {self.width_mm}.")
        if self.length_mm <= 0.0:
            errors.append(f"surface.length_mm must be > 0, got {self.length_mm}.")
        if self.thickness_mm <= 0.0:
            errors.append(f"surface.thickness_mm must be > 0, got {self.thickness_mm}.")
        errors.extend(self.finish.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "boundary_polygon": [pt.to_dict() for pt in self.boundary_polygon],
            "width_mm": float(self.width_mm),
            "length_mm": float(self.length_mm),
            "thickness_mm": float(self.thickness_mm),
            "sweep_angle_deg": float(self.sweep_angle_deg) if self.sweep_angle_deg is not None else None,
            "finish": self.finish.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> PartSurface:
        _require_fields(data, ["boundary_polygon", "width_mm", "length_mm"], "surface")
        poly_raw = data["boundary_polygon"]
        if not isinstance(poly_raw, list):
            raise ValueError("surface.boundary_polygon: expected list of Point2D objects.")
        polygon = [Point2D.from_dict(p) for p in poly_raw]
        finish = (
            SurfaceFinish.from_dict(data["finish"])
            if "finish" in data and data["finish"] is not None
            else SurfaceFinish()
        )
        sweep = data.get("sweep_angle_deg")
        return cls(
            boundary_polygon=polygon,
            width_mm=float(data["width_mm"]),
            length_mm=float(data["length_mm"]),
            thickness_mm=float(data.get("thickness_mm", 8.0)),
            sweep_angle_deg=float(sweep) if sweep is not None else None,
            finish=finish,
        )


# ---------------------------------------------------------------------------
# Layer 2: Connection Ports & Terminals
# ---------------------------------------------------------------------------


@dataclass
class SlotTerminal:
    """Anchor point on a ConnectionPort where a slot centerline terminates."""

    terminal_id: str
    lane_index: int
    position: Point2D
    polarity: str = "standard"

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.terminal_id.strip():
            errors.append("terminal.terminal_id must be non-empty.")
        if self.lane_index < 0:
            errors.append(f"terminal '{self.terminal_id}': lane_index must be >= 0.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "terminal_id": self.terminal_id,
            "lane_index": int(self.lane_index),
            "position": self.position.to_dict(),
            "polarity": self.polarity,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SlotTerminal:
        _require_fields(data, ["terminal_id", "lane_index", "position"], "port.terminals[]")
        return cls(
            terminal_id=str(data["terminal_id"]),
            lane_index=int(data["lane_index"]),
            position=Point2D.from_dict(data["position"]),
            polarity=str(data.get("polarity", "standard")),
        )


VALID_PORT_DIRECTIONS = ("entry", "exit", "both", "custom")
VALID_LATCH_TYPES = ("male", "female", "both", "tabless")


@dataclass
class ConnectionPort:
    """Layer 2: External mating interface with outward normal, traffic direction, latch type, and terminals."""

    port_id: str
    position: Point2D
    normal: Vector2D
    width_mm: float
    latch_type: str = "both"
    terminals: List[SlotTerminal] = field(default_factory=list)
    direction: str = "both"

    @property
    def id(self) -> str:
        """Alias for port_id."""
        return self.port_id

    @property
    def origin(self) -> Point2D:
        """Alias for position."""
        return self.position

    def can_mate_with(self, other: ConnectionPort) -> bool:
        """Return True if mechanical latch_type values are physically compatible."""
        pair = (self.latch_type, other.latch_type)
        return pair in (
            ("both", "both"),
            ("male", "female"),
            ("female", "male"),
            ("tabless", "tabless"),
        )

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.port_id.strip():
            errors.append("port.port_id must be non-empty.")
        mag = self.normal.magnitude()
        if abs(mag - 1.0) > 1e-4:
            errors.append(
                f"port '{self.port_id}': normal vector must be unit length, got magnitude {mag:.6f}."
            )
        if self.width_mm <= 0.0:
            errors.append(f"port '{self.port_id}': width_mm must be > 0, got {self.width_mm}.")
        if self.direction not in VALID_PORT_DIRECTIONS:
            errors.append(
                f"port '{self.port_id}': invalid direction {self.direction!r}; "
                f"expected one of {VALID_PORT_DIRECTIONS}."
            )
        if self.latch_type not in VALID_LATCH_TYPES:
            errors.append(
                f"port '{self.port_id}': invalid latch_type {self.latch_type!r}; "
                f"expected one of {VALID_LATCH_TYPES}."
            )
        if not self.terminals:
            errors.append(f"port '{self.port_id}': must define at least one SlotTerminal.")
        for term in self.terminals:
            errors.extend(term.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "port_id": self.port_id,
            "position": self.position.to_dict(),
            "normal": self.normal.to_dict(),
            "width_mm": float(self.width_mm),
            "direction": self.direction,
            "latch_type": self.latch_type,
            "terminals": [t.to_dict() for t in self.terminals],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ConnectionPort:
        pid = data.get("port_id", data.get("id"))
        pos_raw = data.get("position", data.get("origin"))
        if pid is None or pos_raw is None:
            _require_fields(data, ["port_id", "position", "normal", "width_mm", "terminals"], "ports[]")
        _require_fields(data, ["normal", "width_mm", "terminals"], "ports[]")
        terms_raw = data["terminals"]
        if not isinstance(terms_raw, list):
            raise ValueError(f"port '{pid}': terminals must be a list.")
        return cls(
            port_id=str(pid),
            position=Point2D.from_dict(pos_raw),
            normal=Vector2D.from_dict(data["normal"]),
            width_mm=float(data["width_mm"]),
            latch_type=str(data.get("latch_type", "both")),
            terminals=[SlotTerminal.from_dict(t) for t in terms_raw],
            direction=str(data.get("direction", "both")),
        )


# ---------------------------------------------------------------------------
# Layer 3: Procedural Slots
# ---------------------------------------------------------------------------


@dataclass
class SlotProfile:
    """Cross-sectional dimensions of a slot guide channel and conductor rails (mm)."""

    slot_width_mm: float = 3.2
    slot_depth_mm: float = 7.0
    rail_inset_mm: float = 6.0
    rail_width_mm: float = 1.2

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.slot_width_mm <= 0.0:
            errors.append(f"slot.profile.slot_width_mm must be > 0, got {self.slot_width_mm}.")
        if self.slot_depth_mm <= 0.0:
            errors.append(f"slot.profile.slot_depth_mm must be > 0, got {self.slot_depth_mm}.")
        if self.rail_inset_mm <= self.slot_width_mm:
            errors.append(
                f"slot.profile.rail_inset_mm ({self.rail_inset_mm}) must exceed slot_width_mm ({self.slot_width_mm})."
            )
        if self.rail_width_mm <= 0.0:
            errors.append(f"slot.profile.rail_width_mm must be > 0, got {self.rail_width_mm}.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slot_width_mm": float(self.slot_width_mm),
            "slot_depth_mm": float(self.slot_depth_mm),
            "rail_inset_mm": float(self.rail_inset_mm),
            "rail_width_mm": float(self.rail_width_mm),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SlotProfile:
        return cls(
            slot_width_mm=float(data.get("slot_width_mm", 3.2)),
            slot_depth_mm=float(data.get("slot_depth_mm", 7.0)),
            rail_inset_mm=float(data.get("rail_inset_mm", 6.0)),
            rail_width_mm=float(data.get("rail_width_mm", 1.2)),
        )


@dataclass
class SlotTrack:
    """Layer 3: Parametric guide slot anchored between two Layer 2 terminal IDs."""

    slot_id: str
    start_terminal_id: str
    end_terminal_id: str
    geometry: SlotGeometry
    profile: SlotProfile = field(default_factory=SlotProfile)
    bidirectional: bool = True

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.slot_id.strip():
            errors.append("slot.slot_id must be non-empty.")
        if not self.start_terminal_id.strip():
            errors.append(f"slot '{self.slot_id}': start_terminal_id must be non-empty.")
        if not self.end_terminal_id.strip():
            errors.append(f"slot '{self.slot_id}': end_terminal_id must be non-empty.")
        if self.geometry.length_mm() <= 0.0:
            errors.append(f"slot '{self.slot_id}': geometry length must be > 0.")
        errors.extend(self.profile.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "start_terminal_id": self.start_terminal_id,
            "end_terminal_id": self.end_terminal_id,
            "geometry": self.geometry.to_dict(),
            "profile": self.profile.to_dict(),
            "bidirectional": bool(self.bidirectional),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SlotTrack:
        _require_fields(
            data,
            ["slot_id", "start_terminal_id", "end_terminal_id", "geometry"],
            "slots[]",
        )
        profile = (
            SlotProfile.from_dict(data["profile"])
            if "profile" in data and data["profile"] is not None
            else SlotProfile()
        )
        return cls(
            slot_id=str(data["slot_id"]),
            start_terminal_id=str(data["start_terminal_id"]),
            end_terminal_id=str(data["end_terminal_id"]),
            geometry=geometry_from_dict(data["geometry"]),
            profile=profile,
            bidirectional=bool(data.get("bidirectional", True)),
        )


# ---------------------------------------------------------------------------
# Layer 4: Interaction & Logic
# ---------------------------------------------------------------------------


@dataclass
class TrackSensor:
    """Optical/IR or magnetic track sensor mounted along a monitored slot."""

    sensor_id: str
    sensor_type: str
    position: Point2D
    monitored_slot_id: str

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.sensor_id.strip():
            errors.append("interaction.sensor.sensor_id must be non-empty.")
        if not self.sensor_type.strip():
            errors.append(f"sensor '{self.sensor_id}': sensor_type must be non-empty.")
        if not self.monitored_slot_id.strip():
            errors.append(f"sensor '{self.sensor_id}': monitored_slot_id must be non-empty.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sensor_id": self.sensor_id,
            "sensor_type": self.sensor_type,
            "position": self.position.to_dict(),
            "monitored_slot_id": self.monitored_slot_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TrackSensor:
        _require_fields(
            data,
            ["sensor_id", "sensor_type", "position", "monitored_slot_id"],
            "interaction.sensors[]",
        )
        return cls(
            sensor_id=str(data["sensor_id"]),
            sensor_type=str(data["sensor_type"]),
            position=Point2D.from_dict(data["position"]),
            monitored_slot_id=str(data["monitored_slot_id"]),
        )


@dataclass
class SwitchBranch:
    """Routing state mapping a named switch state to an active Layer 3 slot ID."""

    state_name: str
    active_slot_id: str

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.state_name.strip():
            errors.append("switch.branch.state_name must be non-empty.")
        if not self.active_slot_id.strip():
            errors.append(f"switch.branch '{self.state_name}': active_slot_id must be non-empty.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "state_name": self.state_name,
            "active_slot_id": self.active_slot_id,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SwitchBranch:
        _require_fields(data, ["state_name", "active_slot_id"], "interaction.switches[].branches[]")
        return cls(
            state_name=str(data["state_name"]),
            active_slot_id=str(data["active_slot_id"]),
        )


@dataclass
class TrackSwitch:
    """Dynamic lane flipper / solenoid diverter referencing Layer 3 slots and optional Layer 4 sensor."""

    switch_id: str
    pivot_position: Point2D
    default_slot_id: str
    branches: List[SwitchBranch] = field(default_factory=list)
    trigger_sensor_id: Optional[str] = None
    actuation_type: str = "solenoid"

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.switch_id.strip():
            errors.append("interaction.switch.switch_id must be non-empty.")
        if not self.default_slot_id.strip():
            errors.append(f"switch '{self.switch_id}': default_slot_id must be non-empty.")
        if len(self.branches) < 2:
            errors.append(
                f"switch '{self.switch_id}': must define at least 2 routing branches, got {len(self.branches)}."
            )
        for br in self.branches:
            errors.extend(br.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "switch_id": self.switch_id,
            "pivot_position": self.pivot_position.to_dict(),
            "default_slot_id": self.default_slot_id,
            "branches": [b.to_dict() for b in self.branches],
            "trigger_sensor_id": self.trigger_sensor_id,
            "actuation_type": self.actuation_type,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TrackSwitch:
        _require_fields(
            data,
            ["switch_id", "pivot_position", "default_slot_id", "branches"],
            "interaction.switches[]",
        )
        branches_raw = data["branches"]
        if not isinstance(branches_raw, list):
            raise ValueError(f"switch '{data['switch_id']}': branches must be a list.")
        return cls(
            switch_id=str(data["switch_id"]),
            pivot_position=Point2D.from_dict(data["pivot_position"]),
            default_slot_id=str(data["default_slot_id"]),
            branches=[SwitchBranch.from_dict(b) for b in branches_raw],
            trigger_sensor_id=(
                str(data["trigger_sensor_id"])
                if data.get("trigger_sensor_id") is not None
                else None
            ),
            actuation_type=str(data.get("actuation_type", "solenoid")),
        )


@dataclass
class InteractionLayer:
    """Layer 4: Dynamic flippers, sensors, and routing logic."""

    sensors: List[TrackSensor] = field(default_factory=list)
    switches: List[TrackSwitch] = field(default_factory=list)

    def validate(self) -> List[str]:
        errors: List[str] = []
        for s in self.sensors:
            errors.extend(s.validate())
        for sw in self.switches:
            errors.extend(sw.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sensors": [s.to_dict() for s in self.sensors],
            "switches": [sw.to_dict() for sw in self.switches],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> InteractionLayer:
        if not isinstance(data, dict):
            raise ValueError(f"interaction: expected object/dict, got {type(data).__name__}")
        sensors_raw = data.get("sensors", [])
        switches_raw = data.get("switches", [])
        if not isinstance(sensors_raw, list):
            raise ValueError("interaction.sensors: expected list.")
        if not isinstance(switches_raw, list):
            raise ValueError("interaction.switches: expected list.")
        return cls(
            sensors=[TrackSensor.from_dict(s) for s in sensors_raw],
            switches=[TrackSwitch.from_dict(sw) for sw in switches_raw],
        )


# ---------------------------------------------------------------------------
# Multi-Piece Assembly Metadata
# ---------------------------------------------------------------------------


@dataclass
class AssemblyComponent:
    """Descriptor for an individual modular sub-piece within a compound TrackPart."""

    part_number: str
    name: str
    role: str
    dimensions: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "part_number": self.part_number,
            "name": self.name,
            "role": self.role,
            "dimensions": self.dimensions,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AssemblyComponent:
        _require_fields(data, ["part_number", "name", "role", "dimensions"], "assembly_info.sub_components[]")
        return cls(
            part_number=str(data["part_number"]),
            name=str(data["name"]),
            role=str(data["role"]),
            dimensions=str(data["dimensions"]),
        )


@dataclass
class AssemblyInfo:
    """Metadata describing a multi-piece compound track assembly and its internal joint seams."""

    is_assembly: bool = True
    sub_components: List[AssemblyComponent] = field(default_factory=list)
    joint_offsets_y: List[float] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "is_assembly": bool(self.is_assembly),
            "sub_components": [c.to_dict() for c in self.sub_components],
            "joint_offsets_y": [float(y) for y in self.joint_offsets_y],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AssemblyInfo:
        if not isinstance(data, dict):
            raise ValueError(f"assembly_info: expected object/dict, got {type(data).__name__}")
        return cls(
            is_assembly=bool(data.get("is_assembly", True)),
            sub_components=[AssemblyComponent.from_dict(c) for c in data.get("sub_components", [])],
            joint_offsets_y=[float(y) for y in data.get("joint_offsets_y", [])],
        )


# ---------------------------------------------------------------------------
# Root Entity: TrackPart
# ---------------------------------------------------------------------------


@dataclass
class TrackPart:
    """Root track component aggregating all four decoupled specification layers."""

    part_number: str
    name: str
    brand: str
    scale: str
    system_type: str
    category: str
    surface: PartSurface
    ports: List[ConnectionPort]
    slots: List[SlotTrack]
    interaction: InteractionLayer = field(default_factory=InteractionLayer)
    description: str = ""
    catalog_sku: Optional[str] = None
    subvariant_code: Optional[str] = None
    assembly_info: Optional[AssemblyInfo] = None
    schema_version: str = CURRENT_SCHEMA_VERSION

    @property
    def traffic_flow(self) -> str:
        """Return 'One-Way' if the part has directional ports, switches, or one-way slots; else 'Bi-directional'."""
        if (
            self.interaction.switches
            or any(not s.bidirectional for s in self.slots)
            or any(p.direction in ("entry", "exit") for p in self.ports)
        ):
            return "One-Way"
        return "Bi-directional"

    def validate(self) -> List[str]:
        """Run structural validation on all four layers (non-throwing summary)."""
        errors: List[str] = []
        try:
            SchemaVersion.parse(self.schema_version)
        except ValueError as exc:
            errors.append(f"schema_version: {exc}")

        if not self.part_number.strip():
            errors.append("part_number must be non-empty.")
        if not self.name.strip():
            errors.append("name must be non-empty.")
        if not self.brand.strip():
            errors.append("brand must be non-empty.")
        if not self.scale.strip():
            errors.append("scale must be non-empty.")
        if self.system_type not in ("Analogue", "Digital"):
            errors.append(f"system_type must be 'Analogue' or 'Digital', got {self.system_type!r}.")

        errors.extend(self.surface.validate())
        is_border = self.category.strip().lower() == "border"
        if not is_border and not self.ports:
            errors.append("ports must contain at least one ConnectionPort.")
        for port in self.ports:
            errors.extend(port.validate())
        if not is_border and not self.slots:
            errors.append("slots must contain at least one SlotTrack.")
        for slot in self.slots:
            errors.extend(slot.validate())
        errors.extend(self.interaction.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "schema_version": self.schema_version,
            "part_number": self.part_number,
            "name": self.name,
            "brand": self.brand,
            "scale": self.scale,
            "system_type": self.system_type,
            "category": self.category,
            "description": self.description,
        }
        if self.catalog_sku is not None:
            payload["catalog_sku"] = self.catalog_sku
        if self.subvariant_code is not None:
            payload["subvariant_code"] = self.subvariant_code
        if self.assembly_info is not None:
            payload["assembly_info"] = self.assembly_info.to_dict()
        payload["surface"] = self.surface.to_dict()
        payload["ports"] = [p.to_dict() for p in self.ports]
        payload["slots"] = [s.to_dict() for s in self.slots]
        payload["interaction"] = self.interaction.to_dict()
        return payload

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TrackPart:
        _require_fields(
            data,
            [
                "schema_version",
                "part_number",
                "name",
                "brand",
                "scale",
                "system_type",
                "category",
                "surface",
                "ports",
                "slots",
            ],
            "TrackPart",
        )
        # Validate schema version immediately
        SchemaVersion.parse(str(data["schema_version"]))

        ports_raw = data["ports"]
        if not isinstance(ports_raw, list):
            raise ValueError("TrackPart.ports: expected list.")
        slots_raw = data["slots"]
        if not isinstance(slots_raw, list):
            raise ValueError("TrackPart.slots: expected list.")

        interaction = (
            InteractionLayer.from_dict(data["interaction"])
            if "interaction" in data and data["interaction"] is not None
            else InteractionLayer()
        )
        return cls(
            schema_version=str(data["schema_version"]),
            part_number=str(data["part_number"]),
            name=str(data["name"]),
            brand=str(data["brand"]),
            scale=str(data["scale"]),
            system_type=str(data["system_type"]),
            category=str(data["category"]),
            description=str(data.get("description", "")),
            catalog_sku=str(data["catalog_sku"]) if data.get("catalog_sku") is not None else None,
            subvariant_code=(
                str(data["subvariant_code"]) if data.get("subvariant_code") is not None else None
            ),
            assembly_info=(
                AssemblyInfo.from_dict(data["assembly_info"])
                if data.get("assembly_info") is not None
                else None
            ),
            surface=PartSurface.from_dict(data["surface"]),
            ports=[ConnectionPort.from_dict(p) for p in ports_raw],
            slots=[SlotTrack.from_dict(s) for s in slots_raw],
            interaction=interaction,
        )

    @classmethod
    def from_json(cls, raw: str) -> TrackPart:
        data = json.loads(raw)
        return cls.from_dict(data)


# ---------------------------------------------------------------------------
# Tier 3: Commercial Boxed Sets (PackagingMetadata, SetInventoryItem, CircuitLayout, TrackSet)
# ---------------------------------------------------------------------------


@dataclass
class PackagingMetadata:
    """Physical retail box dimensions (mm), mass (g), and barcode metadata."""

    box_length_mm: float
    box_width_mm: float
    box_height_mm: float
    weight_g: float
    ean: Optional[str] = None

    def validate(self) -> List[str]:
        errors: List[str] = []
        if self.box_length_mm <= 0.0 or self.box_width_mm <= 0.0 or self.box_height_mm <= 0.0:
            errors.append("packaging box dimensions must all be > 0.")
        if self.weight_g <= 0.0:
            errors.append(f"packaging.weight_g must be > 0, got {self.weight_g}.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "box_length_mm": float(self.box_length_mm),
            "box_width_mm": float(self.box_width_mm),
            "box_height_mm": float(self.box_height_mm),
            "weight_g": float(self.weight_g),
        }
        if self.ean is not None:
            payload["ean"] = self.ean
        return payload

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> PackagingMetadata:
        _require_fields(data, ["box_length_mm", "box_width_mm", "box_height_mm", "weight_g"], "packaging")
        return cls(
            box_length_mm=float(data["box_length_mm"]),
            box_width_mm=float(data["box_width_mm"]),
            box_height_mm=float(data["box_height_mm"]),
            weight_g=float(data["weight_g"]),
            ean=str(data["ean"]) if data.get("ean") is not None else None,
        )


@dataclass
class SetInventoryItem:
    """Single Bill-of-Materials line item referencing a catalog TrackPart SKU or qualified part_id."""

    part_number: str
    quantity: int
    description: str = ""
    part_id: Optional[str] = None
    brand: Optional[str] = None

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.part_number.strip() and not (self.part_id and self.part_id.strip()):
            errors.append("inventory[].part_number or part_id must be non-empty.")
        if self.quantity < 1:
            errors.append(f"inventory['{self.part_number}'].quantity must be >= 1, got {self.quantity}.")
        return errors

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "part_number": self.part_number,
            "quantity": int(self.quantity),
            "description": self.description,
        }
        if self.part_id is not None:
            payload["part_id"] = self.part_id
        if self.brand is not None:
            payload["brand"] = self.brand
        return payload

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SetInventoryItem:
        if "part_number" not in data and "part_id" not in data:
            _require_fields(data, ["part_number", "quantity"], "inventory[]")
        _require_fields(data, ["quantity"], "inventory[]")
        pid = str(data["part_id"]) if data.get("part_id") is not None else None
        pnum = str(data["part_number"]) if data.get("part_number") is not None else (pid.split("/")[-1] if pid else "")
        return cls(
            part_number=pnum,
            quantity=int(data["quantity"]),
            description=str(data.get("description", "")),
            part_id=pid,
            brand=str(data["brand"]) if data.get("brand") is not None else None,
        )


@dataclass
class CircuitConnection:
    """Directed step in a canonical CircuitLayout sequence snapping a part's mating ports."""

    part_number: str
    entry_port_id: str = "PORT_A"
    exit_port_id: str = "PORT_B"
    instance_id: Optional[str] = None

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.part_number.strip():
            errors.append("connection.part_number must be non-empty.")
        if not self.entry_port_id.strip():
            errors.append(f"connection '{self.part_number}': entry_port_id must be non-empty.")
        if not self.exit_port_id.strip():
            errors.append(f"connection '{self.part_number}': exit_port_id must be non-empty.")
        if self.entry_port_id == self.exit_port_id:
            errors.append(
                f"connection '{self.part_number}': entry_port_id and exit_port_id must differ."
            )
        return errors

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "part_number": self.part_number,
            "entry_port_id": self.entry_port_id,
            "exit_port_id": self.exit_port_id,
        }
        if self.instance_id is not None:
            payload["instance_id"] = self.instance_id
        return payload

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CircuitConnection:
        _require_fields(data, ["part_number"], "layouts[].connections[]")
        return cls(
            part_number=str(data["part_number"]),
            entry_port_id=str(data.get("entry_port_id", "PORT_A")),
            exit_port_id=str(data.get("exit_port_id", "PORT_B")),
            instance_id=str(data["instance_id"]) if data.get("instance_id") is not None else None,
        )


@dataclass
class CircuitLayout:
    """Reference circuit layout metadata and ordered port-to-port connection sequence."""

    name: str
    footprint_length_mm: float
    footprint_width_mm: float
    running_length_mm: float
    description: str = ""
    connections: List[CircuitConnection] = field(default_factory=list)

    def validate(self) -> List[str]:
        errors: List[str] = []
        if not self.name.strip():
            errors.append("layout.name must be non-empty.")
        if self.footprint_length_mm <= 0.0 or self.footprint_width_mm <= 0.0:
            errors.append(f"layout '{self.name}': footprint dimensions must be > 0.")
        if self.running_length_mm <= 0.0:
            errors.append(f"layout '{self.name}': running_length_mm must be > 0.")
        for conn in self.connections:
            errors.extend(conn.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "footprint_length_mm": float(self.footprint_length_mm),
            "footprint_width_mm": float(self.footprint_width_mm),
            "running_length_mm": float(self.running_length_mm),
            "description": self.description,
            "connections": [c.to_dict() for c in self.connections],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> CircuitLayout:
        _require_fields(data, ["name", "footprint_length_mm", "footprint_width_mm", "running_length_mm"], "layouts[]")
        conns_raw = data.get("connections", [])
        if not isinstance(conns_raw, list):
            raise ValueError(f"layout '{data['name']}': connections must be a list.")
        return cls(
            name=str(data["name"]),
            footprint_length_mm=float(data["footprint_length_mm"]),
            footprint_width_mm=float(data["footprint_width_mm"]),
            running_length_mm=float(data["running_length_mm"]),
            description=str(data.get("description", "")),
            connections=[CircuitConnection.from_dict(c) for c in conns_raw],
        )


@dataclass
class TrackSet:
    """Tier 3: Commercial boxed slot car set aggregating BOM inventory, packaging, and layouts."""

    set_number: str
    name: str
    brand: str
    scale: str
    system_type: str
    packaging: PackagingMetadata
    inventory: List[SetInventoryItem]
    layouts: List[CircuitLayout]
    accessories: List[str] = field(default_factory=list)
    description: str = ""
    entity_type: str = "track_set"
    schema_version: str = CURRENT_SCHEMA_VERSION

    @property
    def total_track_pieces(self) -> int:
        return sum(item.quantity for item in self.inventory)

    @property
    def reference_layouts(self) -> List[CircuitLayout]:
        """Alias for layouts matching the specification terminology."""
        return self.layouts

    def validate(self) -> List[str]:
        errors: List[str] = []
        try:
            SchemaVersion.parse(self.schema_version)
        except ValueError as exc:
            errors.append(f"schema_version: {exc}")
        if not self.set_number.strip():
            errors.append("set_number must be non-empty.")
        if not self.name.strip():
            errors.append("name must be non-empty.")
        if not self.brand.strip():
            errors.append("brand must be non-empty.")
        if not self.inventory:
            errors.append(f"TrackSet '{self.set_number}': inventory must contain at least one item.")
        if not self.layouts:
            errors.append(f"TrackSet '{self.set_number}': layouts must contain at least one CircuitLayout.")
        errors.extend(self.packaging.validate())
        for item in self.inventory:
            errors.extend(item.validate())
        for layout in self.layouts:
            errors.extend(layout.validate())
        return errors

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_type": self.entity_type,
            "schema_version": self.schema_version,
            "set_number": self.set_number,
            "name": self.name,
            "brand": self.brand,
            "scale": self.scale,
            "system_type": self.system_type,
            "description": self.description,
            "packaging": self.packaging.to_dict(),
            "inventory": [i.to_dict() for i in self.inventory],
            "layouts": [l.to_dict() for l in self.layouts],
            "accessories": list(self.accessories),
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TrackSet:
        layouts_key = "layouts" if "layouts" in data else "reference_layouts"
        _require_fields(
            data,
            ["schema_version", "set_number", "name", "brand", "scale", "system_type", "packaging", "inventory", layouts_key],
            "TrackSet",
        )
        SchemaVersion.parse(str(data["schema_version"]))
        return cls(
            entity_type=str(data.get("entity_type", "track_set")),
            schema_version=str(data["schema_version"]),
            set_number=str(data["set_number"]),
            name=str(data["name"]),
            brand=str(data["brand"]),
            scale=str(data["scale"]),
            system_type=str(data["system_type"]),
            description=str(data.get("description", "")),
            packaging=PackagingMetadata.from_dict(data["packaging"]),
            inventory=[SetInventoryItem.from_dict(i) for i in data["inventory"]],
            layouts=[CircuitLayout.from_dict(l) for l in data[layouts_key]],
            accessories=[str(a) for a in data.get("accessories", [])],
        )

    @classmethod
    def from_json(cls, raw: str) -> TrackSet:
        return cls.from_dict(json.loads(raw))
