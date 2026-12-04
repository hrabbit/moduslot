"""Universal Track Part Specification v2.5 Five-Tier Compositional Hierarchy models.

Implements the normalized Five-Tier Compositional Hierarchy (Tiers 1–5):
- Tier 1: Corporate Brand Identity (`Brand`)
- Tier 2: Track Systems (`TrackSystem`) — tooling standards & electrical baselines
- Tier 3: Atomic Track Parts (`TrackPart`) with optional Layer 4 `ElectricalLayer`
- Tier 4: Compound Assemblies (`Assembly`, `is_assembly=True`)
- Tier 5: Commercial Boxed Sets (`TrackSet`, `entity_type="set"`)
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

SPEC_VERSION = "2.5"


def _dedupe_strings(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in values:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


@dataclass
class Brand:
    """Tier 1 Corporate Brand Identity entity (Schema 6.1)."""

    schema_version: str
    brand_id: str
    name: str
    company_name: str | None = None
    trademarks: list[str] = field(default_factory=list)
    headquarters: str | None = None
    website: str | None = None
    ui_presentation: dict[str, Any] = field(default_factory=dict)
    origin: str = "bundled"

    @property
    def primary_color(self) -> str:
        """Return the primary brand hex color token, or a neutral electric blue fallback."""
        color = self.ui_presentation.get("brand_color_primary")
        return str(color) if isinstance(color, str) and color.strip() else "#0284C7"

    @property
    def secondary_color(self) -> str:
        """Return the secondary brand hex color token, or white fallback."""
        color = self.ui_presentation.get("brand_color_secondary")
        return str(color) if isinstance(color, str) and color.strip() else "#FFFFFF"

    @property
    def logo_asset_path(self) -> str | None:
        """Return the optional logo asset path."""
        val = self.ui_presentation.get("logo_asset_path")
        return str(val) if isinstance(val, str) and val.strip() else None

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, origin: str | None = None) -> Brand:
        """Deserialize a ``Brand`` instance from a v2.5 JSON dictionary."""
        ui_pres = data.get("ui_presentation")
        raw_tm = data.get("trademarks", [])
        trademarks = (
            _dedupe_strings([str(t).strip() for t in raw_tm if str(t).strip()])
            if isinstance(raw_tm, list)
            else []
        )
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
        """Serialize this ``Brand`` instance into a v2.5 JSON dictionary."""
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
    """Tier 2 Track System Standard with tooling defaults and electrical baselines (Schema 6.2)."""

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
        """Deserialize a ``TrackSystem`` instance from a v2.5 JSON dictionary."""
        raw_scales = data.get("scales", [])
        scales = (
            _dedupe_strings([str(s).strip() for s in raw_scales if str(s).strip()])
            if isinstance(raw_scales, list)
            else []
        )
        raw_types = data.get("system_types", [])
        system_types = (
            _dedupe_strings([str(s).strip().lower() for s in raw_types if str(s).strip()])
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
        """Serialize this ``TrackSystem`` instance into a v2.5 JSON dictionary."""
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
class ElectricalLayer:
    """Optional Layer 4 electrical powerbase injection and telemetry specification."""

    is_power_feed: bool = False
    feed_type: str | None = None
    supply_voltage_v: float | None = None
    max_current_a: float | None = None
    internal_resistance_ohms: float | None = None
    telemetry_support: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ElectricalLayer:
        """Deserialize an ``ElectricalLayer`` from a Layer 4 ``electrical`` dict."""
        raw_telemetry = data.get("telemetry_support", [])
        telemetry = (
            _dedupe_strings([str(t).strip() for t in raw_telemetry if str(t).strip()])
            if isinstance(raw_telemetry, list)
            else []
        )
        supply_v = data.get("supply_voltage_v")
        max_a = data.get("max_current_a")
        internal_r = data.get("internal_resistance_ohms")
        feed_type = data.get("feed_type")
        return cls(
            is_power_feed=bool(data.get("is_power_feed", False)),
            feed_type=(str(feed_type).strip() if feed_type is not None else None),
            supply_voltage_v=(float(supply_v) if supply_v is not None else None),
            max_current_a=(float(max_a) if max_a is not None else None),
            internal_resistance_ohms=(float(internal_r) if internal_r is not None else None),
            telemetry_support=telemetry,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``ElectricalLayer`` into a JSON-compatible dictionary."""
        payload: dict[str, Any] = {
            "is_power_feed": self.is_power_feed,
        }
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


def _resolve_nominal_voltage(
    baseline: dict[str, Any],
    scales: list[str],
) -> float | None:
    """Resolve scalar nominal supply voltage from ``electrical_baseline``."""
    raw = baseline.get("nominal_supply_voltage_v")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    if isinstance(raw, dict):
        for scale in scales:
            val = raw.get(scale)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val)
        for val in raw.values():
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val)
    return None


def apply_system_defaults(
    part: dict[str, Any],
    track_system: TrackSystem,
    *,
    scales: list[str] | None = None,
) -> list[str]:
    """Cascade Tier 2 ``TrackSystem`` geometry & electrical defaults into ``part`` in-place.

    Only fills missing or ``None`` attributes so explicit per-part physical overrides are
    strictly preserved. Returns a list of inherited field paths for provenance tracking.
    """
    inherited: list[str] = []
    geom_defaults = track_system.geometry_defaults
    effective_scales = scales if scales is not None else list(track_system.scales)

    # Layer 1: Surface dimensions, thickness, and finish
    surface = part.get("surface")
    if isinstance(surface, dict):
        default_width = geom_defaults.get("track_width_mm")
        if default_width is not None:
            if surface.get("width_mm") is None and surface.get("track_width_mm") is None:
                surface["track_width_mm"] = float(default_width)
                surface["width_mm"] = float(default_width)
                inherited.append("surface.track_width_mm")
            elif surface.get("track_width_mm") is None and surface.get("width_mm") is not None:
                surface["track_width_mm"] = float(surface["width_mm"])
            elif surface.get("width_mm") is None and surface.get("track_width_mm") is not None:
                surface["width_mm"] = float(surface["track_width_mm"])

        if surface.get("lane_spacing_mm") is None and "lane_spacing_mm" in geom_defaults:
            surface["lane_spacing_mm"] = float(geom_defaults["lane_spacing_mm"])
            inherited.append("surface.lane_spacing_mm")

        if surface.get("thickness_mm") is None:
            if surface.get("track_thickness_mm") is not None:
                surface["thickness_mm"] = float(surface["track_thickness_mm"])
            elif "track_thickness_mm" in geom_defaults:
                t_val = float(geom_defaults["track_thickness_mm"])
                surface["thickness_mm"] = t_val
                surface["track_thickness_mm"] = t_val
                inherited.append("surface.thickness_mm")
        elif surface.get("track_thickness_mm") is None:
            surface["track_thickness_mm"] = float(surface["thickness_mm"])

        sys_finish = geom_defaults.get("surface_finish")
        if isinstance(sys_finish, dict):
            raw_finish = surface.get("finish")
            finish: dict[str, Any] = raw_finish if isinstance(raw_finish, dict) else {}
            for key in ("material", "color_hex", "texture"):
                if not finish.get(key) and key in sys_finish:
                    finish[key] = sys_finish[key]
                    inherited.append(f"surface.finish.{key}")

            explicit_friction = surface.get("friction_coefficient")
            if explicit_friction is None:
                explicit_friction = finish.get("friction_coefficient")
            if explicit_friction is None:
                explicit_friction = finish.get("grip_coefficient")

            if explicit_friction is None and "friction_coefficient" in sys_finish:
                f_val = float(sys_finish["friction_coefficient"])
                surface["friction_coefficient"] = f_val
                finish["friction_coefficient"] = f_val
                finish["grip_coefficient"] = f_val
                inherited.append("surface.friction_coefficient")
            elif explicit_friction is not None:
                f_val = float(explicit_friction)
                surface.setdefault("friction_coefficient", f_val)
                finish.setdefault("friction_coefficient", f_val)
                finish.setdefault("grip_coefficient", f_val)

            if finish:
                surface["finish"] = finish

    # Layer 2: Port latch mechanism fallback
    latch_defaults = geom_defaults.get("latch_mechanism")
    if isinstance(latch_defaults, dict) and latch_defaults.get("gender_pairing"):
        default_latch = str(latch_defaults["gender_pairing"])
        ports = part.get("ports")
        if isinstance(ports, list):
            latch_inherited = False
            for port in ports:
                if isinstance(port, dict) and not port.get("latch_type"):
                    port["latch_type"] = default_latch
                    latch_inherited = True
            if latch_inherited:
                inherited.append("ports.latch_type")

    # Layer 3: Guide slot profile & conductor rail inset fallback
    sys_slot_profile = geom_defaults.get("slot_profile")
    sys_rails = geom_defaults.get("conductor_rails")
    slots = part.get("slots")
    if isinstance(slots, list) and (
        isinstance(sys_slot_profile, dict) or isinstance(sys_rails, dict)
    ):
        sw_inherited = False
        sd_inherited = False
        ri_inherited = False
        rw_inherited = False
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            profile = slot.get("profile")
            if not isinstance(profile, dict):
                profile = {}
                slot["profile"] = profile

            if isinstance(sys_slot_profile, dict):
                if profile.get("slot_width_mm") is None and "slot_width_mm" in sys_slot_profile:
                    profile["slot_width_mm"] = float(sys_slot_profile["slot_width_mm"])
                    sw_inherited = True
                if profile.get("slot_depth_mm") is None and "slot_depth_mm" in sys_slot_profile:
                    profile["slot_depth_mm"] = float(sys_slot_profile["slot_depth_mm"])
                    sd_inherited = True

            if isinstance(sys_rails, dict):
                if profile.get("rail_inset_mm") is None:
                    raw_inset = sys_rails.get(
                        "rail_inset_from_slot_edge_mm",
                        sys_rails.get("rail_inset_mm"),
                    )
                    if raw_inset is not None:
                        profile["rail_inset_mm"] = float(raw_inset)
                        ri_inherited = True
                if profile.get("rail_width_mm") is None and "rail_width_mm" in sys_rails:
                    profile["rail_width_mm"] = float(sys_rails["rail_width_mm"])
                    rw_inherited = True
                if not profile.get("rail_material") and "material" in sys_rails:
                    profile["rail_material"] = str(sys_rails["material"])

        if sw_inherited:
            inherited.append("slots.profile.slot_width_mm")
        if sd_inherited:
            inherited.append("slots.profile.slot_depth_mm")
        if ri_inherited:
            inherited.append("slots.profile.rail_inset_mm")
        if rw_inherited:
            inherited.append("slots.profile.rail_width_mm")

    # Layer 4: Electrical baseline & power-feed attribute fallback
    baseline = copy.deepcopy(track_system.electrical_baseline)
    part_elec = part.get("electrical")
    if isinstance(part_elec, dict):
        override = part_elec.get("electrical_baseline_override")
        if isinstance(override, dict):
            baseline.update(override)
        if part_elec.get("is_power_feed"):
            if part_elec.get("supply_voltage_v") is None:
                nom_v = _resolve_nominal_voltage(baseline, effective_scales)
                if nom_v is not None:
                    part_elec["supply_voltage_v"] = nom_v
                    inherited.append("electrical.supply_voltage_v")
            if part_elec.get("max_current_a") is None and "max_recommended_current_a" in baseline:
                part_elec["max_current_a"] = float(baseline["max_recommended_current_a"])
                inherited.append("electrical.max_current_a")

    part["electrical_baseline"] = baseline
    if "linear_rail_resistance_ohms_per_m" in baseline:
        inherited.append("electrical_baseline.linear_rail_resistance_ohms_per_m")
    if "joint_contact_resistance_ohms" in baseline:
        inherited.append("electrical_baseline.joint_contact_resistance_ohms")

    return inherited


@dataclass
class TrackPart:
    """Tier 3 Atomic TrackPart model with system inheritance and Layer 4 electricals."""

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
    aliases: list[str] = field(default_factory=list)
    catalog_sku: str | None = None
    qualified_id: str | None = None
    surface: dict[str, Any] = field(default_factory=dict)
    ports: list[dict[str, Any]] = field(default_factory=list)
    slots: list[dict[str, Any]] = field(default_factory=list)
    interaction: dict[str, Any] = field(default_factory=lambda: {"sensors": [], "switches": []})
    electrical: ElectricalLayer | None = None

    @property
    def sku(self) -> str:
        """Return ``catalog_sku`` if set, otherwise ``part_number``."""
        return self.catalog_sku or self.part_number

    def get_port_distance(self, port_a_id: str, port_b_id: str) -> float:
        """Return Euclidean distance in mm between two Layer 2 port origins."""
        by_id: dict[str, dict[str, Any]] = {
            str(p.get("port_id", "")): p for p in self.ports if isinstance(p, dict)
        }
        if port_a_id not in by_id or port_b_id not in by_id:
            msg = f"Unknown port_id in ({port_a_id!r}, {port_b_id!r}) for part {self.part_number!r}"
            raise KeyError(msg)
        pos_a = by_id[port_a_id].get("position", {})
        pos_b = by_id[port_b_id].get("position", {})
        dx = float(pos_a.get("x", 0.0)) - float(pos_b.get("x", 0.0))
        dy = float(pos_a.get("y", 0.0)) - float(pos_b.get("y", 0.0))
        return float((dx * dx + dy * dy) ** 0.5)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        track_system: TrackSystem | None = None,
    ) -> TrackPart:
        """Deserialize a ``TrackPart`` from a v2.5, v2.4, v2.3, or legacy scalar dictionary.

        When ``track_system`` is provided and ``scales`` / ``system_types`` are omitted
        in ``data``, values default from ``track_system``.
        """
        raw_scales = data.get("scales")
        if isinstance(raw_scales, list) and raw_scales:
            scales = _dedupe_strings([str(s).strip() for s in raw_scales if str(s).strip()])
        elif "scale" in data and str(data["scale"]).strip():
            scales = [str(data["scale"]).strip()]
        elif track_system is not None and track_system.scales:
            scales = list(track_system.scales)
        else:
            scales = ["1:32"]

        raw_sys = data.get("system_types")
        if isinstance(raw_sys, list) and raw_sys:
            system_types = _dedupe_strings(
                [str(s).strip().lower() for s in raw_sys if str(s).strip()]
            )
        elif "system_type" in data and str(data["system_type"]).strip():
            system_types = [str(data["system_type"]).strip().lower()]
        elif track_system is not None and track_system.system_types:
            system_types = list(track_system.system_types)
        else:
            system_types = ["analogue", "digital"]

        part_number = str(data.get("part_number") or data.get("id") or "UNKNOWN").strip()
        raw_system_id = data.get("system_id")
        system_id = (
            str(raw_system_id).strip()
            if isinstance(raw_system_id, str) and raw_system_id.strip()
            else (track_system.system_id if track_system is not None else None)
        )

        raw_electrical = data.get("electrical")
        electrical_dict: dict[str, Any] | None = None
        electrical: ElectricalLayer | None = None
        if isinstance(raw_electrical, ElectricalLayer):
            electrical = copy.deepcopy(raw_electrical)
        elif isinstance(raw_electrical, dict):
            electrical_dict = copy.deepcopy(raw_electrical)

        surface = (
            copy.deepcopy(data.get("surface", {})) if isinstance(data.get("surface"), dict) else {}
        )
        ports = copy.deepcopy(data.get("ports", [])) if isinstance(data.get("ports"), list) else []
        slots = copy.deepcopy(data.get("slots", [])) if isinstance(data.get("slots"), list) else []

        if track_system is not None:
            cascade_target: dict[str, Any] = {
                "surface": surface,
                "ports": ports,
                "slots": slots,
            }
            if electrical_dict is not None:
                cascade_target["electrical"] = electrical_dict
            apply_system_defaults(cascade_target, track_system, scales=scales)

        if electrical is None and electrical_dict is not None:
            electrical = ElectricalLayer.from_dict(electrical_dict)

        return cls(
            part_number=part_number,
            name=str(data.get("name", part_number)),
            brand=str(data.get("brand", "Unknown")),
            category=str(data.get("category", "Uncategorized")),
            scales=scales,
            system_types=system_types,
            schema_version=str(data.get("schema_version", SPEC_VERSION)),
            system_id=system_id,
            is_assembly=bool(data.get("is_assembly", False)),
            description=str(data.get("description", "")),
            aliases=_dedupe_strings(
                [str(a).strip() for a in data.get("aliases", []) if str(a).strip()]
            )
            if isinstance(data.get("aliases"), list)
            else [],
            catalog_sku=(str(data["catalog_sku"]) if data.get("catalog_sku") is not None else None),
            qualified_id=(
                str(data["qualified_id"]) if data.get("qualified_id") is not None else None
            ),
            surface=surface,
            ports=ports,
            slots=slots,
            interaction=copy.deepcopy(data.get("interaction", {"sensors": [], "switches": []}))
            if isinstance(data.get("interaction"), dict)
            else {"sensors": [], "switches": []},
            electrical=electrical,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``TrackPart`` into a v2.5 dictionary."""
        payload: dict[str, Any] = {
            "schema_version": self.schema_version,
            "part_number": self.part_number,
            "name": self.name,
            "brand": self.brand,
            "scales": list(self.scales),
            "system_types": list(self.system_types),
            "category": self.category,
            "description": self.description,
            "surface": copy.deepcopy(self.surface),
            "ports": copy.deepcopy(self.ports),
            "slots": copy.deepcopy(self.slots),
            "interaction": copy.deepcopy(self.interaction),
        }
        if self.system_id is not None:
            payload["system_id"] = self.system_id
        if self.is_assembly:
            payload["is_assembly"] = True
        if self.catalog_sku is not None:
            payload["catalog_sku"] = self.catalog_sku
        if self.qualified_id is not None:
            payload["qualified_id"] = self.qualified_id
        if self.electrical is not None:
            payload["electrical"] = self.electrical.to_dict()
        return payload


@dataclass
class Assembly(TrackPart):
    """Tier 4 Compound Multi-Piece Assembly with internal joints and unified ports (Schema 6.4)."""

    is_assembly: bool = True
    assembly_info: dict[str, Any] = field(default_factory=dict)

    @property
    def component_parts(self) -> list[Any]:
        """Return the ordered list of sub-component parts comprising this assembly."""
        raw = self.assembly_info.get("component_parts", [])
        return list(raw) if isinstance(raw, list) else []

    @property
    def joint_offsets_y(self) -> list[float]:
        """Return longitudinal internal joint Y-offsets in millimeters."""
        raw = self.assembly_info.get("joint_offsets_y", [])
        return [float(v) for v in raw] if isinstance(raw, list) else []

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        track_system: TrackSystem | None = None,
    ) -> Assembly:
        """Deserialize an ``Assembly`` from a v2.5 compound assembly JSON dictionary."""
        base = TrackPart.from_dict(data, track_system=track_system)
        raw_info = data.get("assembly_info")
        assembly_info = copy.deepcopy(raw_info) if isinstance(raw_info, dict) else {}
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
            catalog_sku=base.catalog_sku,
            qualified_id=base.qualified_id,
            surface=base.surface,
            ports=base.ports,
            slots=base.slots,
            interaction=base.interaction,
            electrical=base.electrical,
            assembly_info=assembly_info,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``Assembly`` into a v2.5 dictionary."""
        payload = super().to_dict()
        payload["is_assembly"] = True
        payload["assembly_info"] = copy.deepcopy(self.assembly_info)
        return payload


@dataclass
class TrackSet:
    """Tier 5 Commercial Boxed Set with BOM inventory, packaging, and layouts (Schema 6.5)."""

    set_number: str
    name: str
    brand: str = "Unknown"
    entity_type: str = "set"
    schema_version: str = SPEC_VERSION
    brand_id: str | None = None
    system_id: str | None = None
    scales: list[str] = field(default_factory=lambda: ["1:32"])
    system_types: list[str] = field(default_factory=lambda: ["analogue"])
    description: str = ""
    packaging: dict[str, Any] = field(default_factory=dict)
    inventory: list[dict[str, Any]] = field(default_factory=list)
    accessories: list[Any] = field(default_factory=list)
    layouts: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        *,
        track_system: TrackSystem | None = None,
    ) -> TrackSet:
        """Deserialize a ``TrackSet`` from a v2.5 (or legacy ``track_set``) JSON dictionary."""
        raw_scales = data.get("scales")
        if isinstance(raw_scales, list) and raw_scales:
            scales = _dedupe_strings([str(s).strip() for s in raw_scales if str(s).strip()])
        elif "scale" in data and str(data["scale"]).strip():
            scales = [str(data["scale"]).strip()]
        elif track_system is not None and track_system.scales:
            scales = list(track_system.scales)
        else:
            scales = ["1:32"]

        raw_sys = data.get("system_types")
        if isinstance(raw_sys, list) and raw_sys:
            system_types = _dedupe_strings(
                [str(s).strip().lower() for s in raw_sys if str(s).strip()]
            )
        elif "system_type" in data and str(data["system_type"]).strip():
            system_types = [str(data["system_type"]).strip().lower()]
        elif track_system is not None and track_system.system_types:
            system_types = list(track_system.system_types)
        else:
            system_types = ["analogue"]

        raw_brand_id = data.get("brand_id")
        brand_id = (
            str(raw_brand_id).strip()
            if isinstance(raw_brand_id, str) and raw_brand_id.strip()
            else (track_system.brand_id if track_system is not None else None)
        )
        raw_system_id = data.get("system_id")
        system_id = (
            str(raw_system_id).strip()
            if isinstance(raw_system_id, str) and raw_system_id.strip()
            else (track_system.system_id if track_system is not None else None)
        )

        set_number = str(data.get("set_number") or data.get("id") or "UNKNOWN").strip()
        return cls(
            set_number=set_number,
            name=str(data.get("name", set_number)),
            brand=str(data.get("brand", "Unknown")),
            entity_type=str(data.get("entity_type", "set") or "set"),
            schema_version=str(data.get("schema_version", SPEC_VERSION)),
            brand_id=brand_id,
            system_id=system_id,
            scales=scales,
            system_types=system_types,
            description=str(data.get("description", "")),
            packaging=copy.deepcopy(data.get("packaging", {}))
            if isinstance(data.get("packaging"), dict)
            else {},
            inventory=copy.deepcopy(data.get("inventory", []))
            if isinstance(data.get("inventory"), list)
            else [],
            accessories=copy.deepcopy(data.get("accessories", []))
            if isinstance(data.get("accessories"), list)
            else [],
            layouts=copy.deepcopy(data.get("layouts", []))
            if isinstance(data.get("layouts"), list)
            else [],
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ``TrackSet`` into a v2.5 JSON dictionary."""
        payload: dict[str, Any] = {
            "schema_version": self.schema_version,
            "entity_type": self.entity_type,
            "set_number": self.set_number,
            "name": self.name,
            "brand": self.brand,
            "scales": list(self.scales),
            "system_types": list(self.system_types),
            "description": self.description,
            "packaging": copy.deepcopy(self.packaging),
            "inventory": copy.deepcopy(self.inventory),
        }
        if self.brand_id is not None:
            payload["brand_id"] = self.brand_id
        if self.system_id is not None:
            payload["system_id"] = self.system_id
        if self.accessories:
            payload["accessories"] = copy.deepcopy(self.accessories)
        if self.layouts:
            payload["layouts"] = copy.deepcopy(self.layouts)
        return payload
