"""Central in-memory Part & Set catalog registry with dual-index qualified IDs."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from slotcar_engine.core.schema import TrackPart, TrackSet


@dataclass
class CatalogRegistry:
    """Dual-index registry mapping both qualified IDs (<brand>/<category>/<sku>) and local SKUs."""

    parts_by_qualified_id: Dict[str, TrackPart] = field(default_factory=dict)
    parts_by_sku: Dict[str, TrackPart] = field(default_factory=dict)
    part_qualified_ids: Dict[str, str] = field(default_factory=dict)  # sku -> qualified_id

    sets_by_qualified_id: Dict[str, TrackSet] = field(default_factory=dict)
    sets_by_number: Dict[str, TrackSet] = field(default_factory=dict)
    set_qualified_ids: Dict[str, str] = field(default_factory=dict)  # set_number -> qualified_id

    def register_part(self, qualified_id: str, part: TrackPart) -> None:
        self.parts_by_qualified_id[qualified_id] = part
        self.parts_by_sku[part.part_number] = part
        self.part_qualified_ids[part.part_number] = qualified_id
        # Also allow lookup by catalog_sku if unique and not already taken
        if part.catalog_sku and part.catalog_sku not in self.parts_by_sku:
            self.parts_by_sku[part.catalog_sku] = part

    def register_set(self, qualified_id: str, track_set: TrackSet) -> None:
        self.sets_by_qualified_id[qualified_id] = track_set
        self.sets_by_number[track_set.set_number] = track_set
        self.set_qualified_ids[track_set.set_number] = qualified_id

    def resolve_part(self, identifier: str, brand: Optional[str] = None) -> Optional[TrackPart]:
        """Resolve a TrackPart by qualified ID, local SKU, or (brand + local SKU)."""
        if identifier in self.parts_by_qualified_id:
            return self.parts_by_qualified_id[identifier]
        if brand:
            brand_prefix = f"{brand.strip().lower()}/"
            for qid, part in self.parts_by_qualified_id.items():
                if qid.lower().startswith(brand_prefix) and (
                    part.part_number == identifier or part.catalog_sku == identifier
                ):
                    return part
        return self.parts_by_sku.get(identifier)

    def resolve_set(self, identifier: str) -> Optional[TrackSet]:
        if identifier in self.sets_by_qualified_id:
            return self.sets_by_qualified_id[identifier]
        return self.sets_by_number.get(identifier)

    def all_parts(self) -> List[TrackPart]:
        return sorted(
            self.parts_by_qualified_id.values(),
            key=lambda p: (p.brand.lower(), p.scale.lower(), p.part_number.lower()),
        )

    def all_sets(self) -> List[TrackSet]:
        return sorted(
            self.sets_by_qualified_id.values(),
            key=lambda s: (s.brand.lower(), s.scale.lower(), s.set_number.lower()),
        )

    def as_part_lookup_dict(self) -> Dict[str, TrackPart]:
        """Return a combined dict indexed by both qualified IDs and local SKUs."""
        combined: Dict[str, TrackPart] = {}
        combined.update(self.parts_by_sku)
        combined.update(self.parts_by_qualified_id)
        return combined

    def as_set_lookup_dict(self) -> Dict[str, TrackSet]:
        """Return a combined dict indexed by both qualified IDs and set numbers."""
        combined: Dict[str, TrackSet] = {}
        combined.update(self.sets_by_number)
        combined.update(self.sets_by_qualified_id)
        return combined

    def qualified_id_for_part(self, part: TrackPart) -> str:
        if part.part_number in self.part_qualified_ids:
            return self.part_qualified_ids[part.part_number]
        for qid, p in self.parts_by_qualified_id.items():
            if p.part_number == part.part_number and p.brand == part.brand:
                return qid
        return f"{part.brand.lower().replace(' ', '_')}/{part.scale.replace(':', '')}/{part.part_number}"

    def qualified_id_for_set(self, track_set: TrackSet) -> str:
        if track_set.set_number in self.set_qualified_ids:
            return self.set_qualified_ids[track_set.set_number]
        return f"{track_set.brand.lower().replace(' ', '_')}/{track_set.set_number}"
