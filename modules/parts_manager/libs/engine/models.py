"""Generic Specification v2.5 dataclasses for slot car track catalog entities.

Strictly brand-agnostic and scale-agnostic data models covering Tiers 1–5
and Layers 1–4 of the Universal Slot Car Track Part Specification (v2.5).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

SPEC_VERSION = "2.5"


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


@dataclass(frozen=True)
class Surface:
    """Layer 1 physical roadbed boundary polygon and surface finish parameters."""

    boundary_polygon: tuple[tuple[float, float], ...]
    width_mm: float
    thickness_mm: float = 8.0
    length_mm: float | None = None
    sweep_angle_deg: float | None = None
    lane_spacing_mm: float | None = None
    finish: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        geometry_defaults: dict[str, Any] | None = None,
    ) -> Surface:
        defaults = geometry_defaults if isinstance(geometry_defaults, dict) else {}
        raw_poly = data.get("boundary_polygon", [])
        polygon = tuple(
            (float(pt["x"]), float(pt["y"]))
            for pt in raw_poly
            if isinstance(pt, dict) and "x" in pt and "y" in pt
        )
        raw_width = data.get(
            "width_mm", data.get("track_width_mm", defaults.get("track_width_mm", 0.0))
        )
        width = float(raw_width)
        raw_thickness = data.get(
            "thickness_mm",
            data.get("track_thickness_mm", defaults.get("track_thickness_mm", 8.0)),
        )
        length_raw = data.get("length_mm")
        sweep_raw = data.get("sweep_angle_deg")
        spacing_raw = data.get("lane_spacing_mm", defaults.get("lane_spacing_mm"))
        finish_raw = data.get("finish")
        finish = copy.deepcopy(finish_raw) if isinstance(finish_raw, dict) else {}
        sys_finish = defaults.get("surface_finish")
        if isinstance(sys_finish, dict):
            for key in ("material", "color_hex", "texture"):
                if not finish.get(key) and key in sys_finish:
                    finish[key] = sys_finish[key]
            if (
                "friction_coefficient" not in finish
                and "grip_coefficient" not in finish
                and "friction_coefficient" in sys_finish
            ):
                f_val = float(sys_finish["friction_coefficient"])
                finish["friction_coefficient"] = f_val
                finish["grip_coefficient"] = f_val
        return cls(
            boundary_polygon=polygon,
            width_mm=width,
            thickness_mm=float(raw_thickness),
            length_mm=float(length_raw) if length_raw is not None else None,
            sweep_angle_deg=float(sweep_raw) if sweep_raw is not None else None,
            lane_spacing_mm=float(spacing_raw) if spacing_raw is not None else None,
            finish=finish,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "boundary_polygon": [{"x": x, "y": y} for x, y in self.boundary_polygon],
            "width_mm": self.width_mm,
            "thickness_mm": self.thickness_mm,
        }
        if self.length_mm is not None:
            payload["length_mm"] = self.length_mm
        if self.sweep_angle_deg is not None:
            payload["sweep_angle_deg"] = self.sweep_angle_deg
        if self.lane_spacing_mm is not None:
            payload["lane_spacing_mm"] = self.lane_spacing_mm
        if self.finish:
            payload["finish"] = copy.deepcopy(self.finish)
        return payload


@dataclass(frozen=True)
class SlotTerminal:
    """Layer 2 discrete lane terminal pin anchored on a connection port."""

    terminal_id: str
    lane_index: int
    x: float
    y: float
    polarity: str = "standard"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SlotTerminal:
        pos = data.get("position", {})
        return cls(
            terminal_id=str(data.get("terminal_id", "")).strip(),
            lane_index=int(data.get("lane_index", 0)),
            x=float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0,
            y=float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0,
            polarity=str(data.get("polarity", "standard")).strip() or "standard",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "terminal_id": self.terminal_id,
            "lane_index": self.lane_index,
            "position": {"x": self.x, "y": self.y},
            "polarity": self.polarity,
        }


@dataclass(frozen=True)
class ConnectionPort:
    """Layer 2 topological mating port with outward unit normal and terminals."""

    port_id: str
    x: float
    y: float
    nx: float
    ny: float
    width_mm: float
    direction: str = "both"
    latch_type: str = "both"
    terminals: tuple[SlotTerminal, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConnectionPort:
        pos = data.get("position", {})
        nrm = data.get("normal", {})
        raw_terms = data.get("terminals", [])
        terminals = tuple(
            SlotTerminal.from_dict(term) for term in raw_terms if isinstance(term, dict)
        )
        return cls(
            port_id=str(data.get("port_id", "")).strip(),
            x=float(pos.get("x", 0.0)) if isinstance(pos, dict) else 0.0,
            y=float(pos.get("y", 0.0)) if isinstance(pos, dict) else 0.0,
            nx=float(nrm.get("dx", 0.0)) if isinstance(nrm, dict) else 0.0,
            ny=float(nrm.get("dy", 0.0)) if isinstance(nrm, dict) else 0.0,
            width_mm=float(data.get("width_mm", 0.0)),
            direction=str(data.get("direction", "both")).strip() or "both",
            latch_type=str(data.get("latch_type", "both")).strip() or "both",
            terminals=terminals,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "port_id": self.port_id,
            "position": {"x": self.x, "y": self.y},
            "normal": {"dx": self.nx, "dy": self.ny},
            "width_mm": self.width_mm,
            "direction": self.direction,
            "latch_type": self.latch_type,
            "terminals": [t.to_dict() for t in self.terminals],
        }


@dataclass(frozen=True)
class SlotTrack:
    """Layer 3 continuous guide slot path connecting two Layer 2 terminals."""

    slot_id: str
    start_terminal_id: str
    end_terminal_id: str
    geometry: dict[str, Any]
    profile: dict[str, Any] = field(default_factory=dict)
    bidirectional: bool = True

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        geometry_defaults: dict[str, Any] | None = None,
    ) -> SlotTrack:
        geom = data.get("geometry")
        prof = data.get("profile")
        profile = copy.deepcopy(prof) if isinstance(prof, dict) else {}
        if isinstance(geometry_defaults, dict):
            sys_slot_profile = geometry_defaults.get("slot_profile")
            if isinstance(sys_slot_profile, dict):
                if profile.get("slot_width_mm") is None and "slot_width_mm" in sys_slot_profile:
                    profile["slot_width_mm"] = float(sys_slot_profile["slot_width_mm"])
                if profile.get("slot_depth_mm") is None and "slot_depth_mm" in sys_slot_profile:
                    profile["slot_depth_mm"] = float(sys_slot_profile["slot_depth_mm"])
            sys_rails = geometry_defaults.get("conductor_rails")
            if isinstance(sys_rails, dict):
                if profile.get("rail_inset_mm") is None:
                    raw_inset = sys_rails.get(
                        "rail_inset_from_slot_edge_mm",
                        sys_rails.get("rail_inset_mm"),
                    )
                    if raw_inset is not None:
                        profile["rail_inset_mm"] = float(raw_inset)
                if profile.get("rail_width_mm") is None and "rail_width_mm" in sys_rails:
                    profile["rail_width_mm"] = float(sys_rails["rail_width_mm"])
        return cls(
            slot_id=str(data.get("slot_id", "")).strip(),
            start_terminal_id=str(data.get("start_terminal_id", "")).strip(),
            end_terminal_id=str(data.get("end_terminal_id", "")).strip(),
            geometry=copy.deepcopy(geom) if isinstance(geom, dict) else {},
            profile=profile,
            bidirectional=bool(data.get("bidirectional", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot_id": self.slot_id,
            "start_terminal_id": self.start_terminal_id,
            "end_terminal_id": self.end_terminal_id,
            "geometry": copy.deepcopy(self.geometry),
            "profile": copy.deepcopy(self.profile),
            "bidirectional": self.bidirectional,
        }


@dataclass
class ElectricalLayer:
    """Layer 4 electrical powerbase feed and telemetry specification."""

    is_power_feed: bool = False
    feed_type: str | None = None
    supply_voltage_v: float | None = None
    max_current_a: float | None = None
    internal_resistance_ohms: float | None = None
    telemetry_support: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElectricalLayer:
        raw_tel = data.get("telemetry_support", [])
        telemetry = (
            _dedupe([str(t).strip() for t in raw_tel if str(t).strip()])
            if isinstance(raw_tel, list)
            else []
        )
        return cls(
            is_power_feed=bool(data.get("is_power_feed", False)),
            feed_type=(
                str(data["feed_type"]).strip() if data.get("feed_type") is not None else None
            ),
            supply_voltage_v=(
                float(data["supply_voltage_v"])
                if data.get("supply_voltage_v") is not None
                else None
            ),
            max_current_a=(
                float(data["max_current_a"]) if data.get("max_current_a") is not None else None
            ),
            internal_resistance_ohms=(
                float(data["internal_resistance_ohms"])
                if data.get("internal_resistance_ohms") is not None
                else None
            ),
            telemetry_support=telemetry,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"is_power_feed": self.is_power_feed}
        if self.feed_type is not None:
            payload["feed_type"] = self.feed_type
        if self.supply_voltage_v is not None:
            payload["supply_voltage_v"] = self.supply_voltage_v
        if self.max_current_a is not None:
            payload["max_current_a"] = self.max_current_a
        if self.internal_resistance_ohms is not None:
            payload["internal_resistance_ohms"] = self.internal_resistance_ohms
        if self.telemetry_support:
            payload["telemetry_support"] = list(self.telemetry_support)
        return payload


@dataclass
class Brand:
    """Tier 1 Corporate Brand Identity entity."""

    schema_version: str
    brand_id: str
    name: str
    company_name: str | None = None
    trademarks: list[str] = field(default_factory=list)
    headquarters: str | None = None
    website: str | None = None
    ui_presentation: dict[str, Any] = field(default_factory=dict)
    origin: str = "bundled"

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, origin: str | None = None) -> Brand:
        raw_tm = data.get("trademarks", [])
        trademarks = (
            _dedupe([str(t).strip() for t in raw_tm if str(t).strip()])
            if isinstance(raw_tm, list)
            else []
        )
        ui_pres = data.get("ui_presentation")
        return cls(
            schema_version=str(data.get("schema_version", SPEC_VERSION)),
            brand_id=str(data.get("brand_id", "")).strip(),
            name=str(data.get("name", "")).strip(),
            company_name=(
                str(data["company_name"]).strip() if data.get("company_name") is not None else None
            ),
            trademarks=trademarks,
            headquarters=(
                str(data["headquarters"]).strip() if data.get("headquarters") is not None else None
            ),
            website=(str(data["website"]).strip() if data.get("website") is not None else None),
            ui_presentation=copy.deepcopy(ui_pres) if isinstance(ui_pres, dict) else {},
            origin=origin or str(data.get("origin", "bundled")),
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schema_version": self.schema_version,
            "brand_id": self.brand_id,
            "name": self.name,
            "ui_presentation": copy.deepcopy(self.ui_presentation),
            "origin": self.origin,
        }
        if self.company_name is not None:
            payload["company_name"] = self.company_name
        if self.trademarks:
            payload["trademarks"] = list(self.trademarks)
        if self.headquarters is not None:
            payload["headquarters"] = self.headquarters
        if self.website is not None:
            payload["website"] = self.website
        return payload


@dataclass
class TrackSystem:
    """Tier 2 Track System standard defining geometry defaults and electrical baseline."""

    schema_version: str
    system_id: str
    brand_id: str
    name: str
    scales: list[str]
    system_types: list[str]
    geometry_defaults: dict[str, Any]
    electrical_baseline: dict[str, Any]
    origin: str = "bundled"

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, origin: str | None = None) -> TrackSystem:
        raw_scales = data.get("scales", [])
        scales = (
            _dedupe([str(s).strip() for s in raw_scales if str(s).strip()])
            if isinstance(raw_scales, list)
            else []
        )
        raw_types = data.get("system_types", [])
        system_types = (
            _dedupe([str(s).strip().lower() for s in raw_types if str(s).strip()])
            if isinstance(raw_types, list)
            else []
        )
        geom = data.get("geometry_defaults")
        elec = data.get("electrical_baseline")
        return cls(
            schema_version=str(data.get("schema_version", SPEC_VERSION)),
            system_id=str(data.get("system_id", "")).strip(),
            brand_id=str(data.get("brand_id", "")).strip(),
            name=str(data.get("name", "")).strip(),
            scales=scales,
            system_types=system_types,
            geometry_defaults=copy.deepcopy(geom) if isinstance(geom, dict) else {},
            electrical_baseline=copy.deepcopy(elec) if isinstance(elec, dict) else {},
            origin=origin or str(data.get("origin", "bundled")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "system_id": self.system_id,
            "brand_id": self.brand_id,
            "name": self.name,
            "scales": list(self.scales),
            "system_types": list(self.system_types),
            "geometry_defaults": copy.deepcopy(self.geometry_defaults),
            "electrical_baseline": copy.deepcopy(self.electrical_baseline),
            "origin": self.origin,
        }


@dataclass
class TrackPart:
    """Tier 3 Atomic Track Part conforming to Specification v2.5."""

    part_number: str
    name: str
    brand: str
    category: str = "Uncategorized"
    scales: list[str] = field(default_factory=lambda: ["1:32"])
    system_types: list[str] = field(default_factory=lambda: ["analogue", "digital"])
    schema_version: str = SPEC_VERSION
    system_id: str | None = None
    is_assembly: bool = False
    description: str = ""
    surface: Surface | None = None
    ports: list[ConnectionPort] = field(default_factory=list)
    slots: list[SlotTrack] = field(default_factory=list)
    interaction: dict[str, Any] = field(default_factory=lambda: {"sensors": [], "switches": []})
    electrical: ElectricalLayer | None = None
    origin: str = "bundled"

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        origin: str | None = None,
        track_system: TrackSystem | None = None,
    ) -> TrackPart:
        geom_defaults = track_system.geometry_defaults if track_system is not None else None
        raw_surface = data.get("surface")
        surface = (
            Surface.from_dict(raw_surface, geometry_defaults=geom_defaults)
            if isinstance(raw_surface, dict)
            else None
        )
        raw_ports = data.get("ports", [])
        ports = [ConnectionPort.from_dict(p) for p in raw_ports if isinstance(p, dict)]
        raw_slots = data.get("slots", [])
        slots = [
            SlotTrack.from_dict(s, geometry_defaults=geom_defaults)
            for s in raw_slots
            if isinstance(s, dict)
        ]
        raw_elec = data.get("electrical")
        electrical = ElectricalLayer.from_dict(raw_elec) if isinstance(raw_elec, dict) else None
        raw_scales = data.get("scales", [])
        if isinstance(raw_scales, list) and raw_scales:
            scales = _dedupe([str(s).strip() for s in raw_scales if str(s).strip()])
        elif "scale" in data and str(data["scale"]).strip():
            scales = [str(data["scale"]).strip()]
        elif track_system is not None and track_system.scales:
            scales = list(track_system.scales)
        else:
            scales = ["1:32"]
        raw_types = data.get("system_types", [])
        if isinstance(raw_types, list) and raw_types:
            system_types = _dedupe([str(s).strip().lower() for s in raw_types if str(s).strip()])
        elif "system_type" in data and str(data["system_type"]).strip():
            system_types = [str(data["system_type"]).strip().lower()]
        elif track_system is not None and track_system.system_types:
            system_types = list(track_system.system_types)
        else:
            system_types = ["analogue"]
        system_id = (
            str(data["system_id"]).strip()
            if data.get("system_id")
            else (track_system.system_id if track_system is not None else None)
        )
        return cls(
            part_number=str(data.get("part_number") or data.get("id") or "UNKNOWN").strip(),
            name=str(data.get("name", "")).strip(),
            brand=str(data.get("brand", "Unknown")).strip(),
            category=str(data.get("category", "Uncategorized")).strip(),
            scales=scales,
            system_types=system_types,
            schema_version=str(data.get("schema_version", SPEC_VERSION)),
            system_id=system_id,
            is_assembly=bool(data.get("is_assembly", False)),
            description=str(data.get("description", "")),
            surface=surface,
            ports=ports,
            slots=slots,
            interaction=(
                copy.deepcopy(data["interaction"])
                if isinstance(data.get("interaction"), dict)
                else {"sensors": [], "switches": []}
            ),
            electrical=electrical,
            origin=origin or str(data.get("origin", "bundled")),
        )


@dataclass
class Assembly(TrackPart):
    """Tier 4 Compound Multi-Piece Assembly."""

    is_assembly: bool = True
    assembly_info: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        origin: str | None = None,
        track_system: TrackSystem | None = None,
    ) -> Assembly:
        base = TrackPart.from_dict(data, origin=origin, track_system=track_system)
        raw_info = data.get("assembly_info")
        return cls(
            part_number=base.part_number,
            name=base.name,
            brand=base.brand,
            category=base.category,
            scales=base.scales,
            system_types=base.system_types,
            schema_version=base.schema_version,
            system_id=base.system_id,
            is_assembly=True,
            description=base.description,
            surface=base.surface,
            ports=base.ports,
            slots=base.slots,
            interaction=base.interaction,
            electrical=base.electrical,
            origin=base.origin,
            assembly_info=copy.deepcopy(raw_info) if isinstance(raw_info, dict) else {},
        )


@dataclass
class TrackSet:
    """Tier 5 Commercial Boxed Track Set."""

    set_number: str
    name: str
    brand: str
    entity_type: str = "set"
    schema_version: str = SPEC_VERSION
    system_id: str | None = None
    scales: list[str] = field(default_factory=lambda: ["1:32"])
    system_types: list[str] = field(default_factory=lambda: ["analogue"])
    inventory: list[dict[str, Any]] = field(default_factory=list)
    origin: str = "bundled"

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, origin: str | None = None) -> TrackSet:
        raw_inv = data.get("inventory", [])
        return cls(
            set_number=str(data.get("set_number") or data.get("id") or "UNKNOWN").strip(),
            name=str(data.get("name", "")).strip(),
            brand=str(data.get("brand", "Unknown")).strip(),
            entity_type=str(data.get("entity_type", "set")).strip(),
            schema_version=str(data.get("schema_version", SPEC_VERSION)),
            system_id=(str(data["system_id"]).strip() if data.get("system_id") else None),
            scales=list(data.get("scales", ["1:32"])),
            system_types=list(data.get("system_types", ["analogue"])),
            inventory=copy.deepcopy(raw_inv) if isinstance(raw_inv, list) else [],
            origin=origin or str(data.get("origin", "bundled")),
        )


__all__ = [
    "SPEC_VERSION",
    "Assembly",
    "Brand",
    "ConnectionPort",
    "ElectricalLayer",
    "SlotTerminal",
    "SlotTrack",
    "Surface",
    "TrackPart",
    "TrackSet",
    "TrackSystem",
]
