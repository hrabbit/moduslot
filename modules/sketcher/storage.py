"""Native ``.mssketch`` JSON persistence and MRU recent sketches manager."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from moduslot.core import paths
from moduslot.core.config import ConfigManager, get_config_manager

SKETCH_FORMAT_VERSION = "1.0"
SKETCH_FILE_EXTENSION = ".mssketch"
MAX_RECENT_SKETCHES = 10


def _normalize_generated_track_metadata(track: dict[str, Any] | None) -> dict[str, Any] | None:
    """Ensure ``generated_track['metadata']`` includes ``track_mode`` and ``flow_direction``."""
    if not isinstance(track, dict):
        return None
    normalized = dict(track)
    raw_meta = normalized.get("metadata")
    meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
    raw_mode = meta.get("track_mode", normalized.get("track_mode", "analog"))
    raw_flow = meta.get("flow_direction", normalized.get("flow_direction", "forward"))
    meta["track_mode"] = "digital" if str(raw_mode).strip().lower() == "digital" else "analog"
    meta["flow_direction"] = "reverse" if str(raw_flow).strip().lower() == "reverse" else "forward"
    normalized["metadata"] = meta
    return normalized


@dataclass
class SketchDocument:
    """Serializable native ``.mssketch`` document payload."""

    space_id: str = ""
    space_path: str | None = None
    brand_id: str = "scalextric"
    system_id: str = "scalextric_sport_132"
    stroke_points: list[tuple[float, float]] = field(default_factory=list)
    is_closed: bool = False
    generated_track: dict[str, Any] | None = None
    format_version: str = SKETCH_FORMAT_VERSION

    def to_dict(self) -> dict[str, Any]:
        """Serialize into a JSON-compatible dictionary."""
        return {
            "format_version": self.format_version,
            "space_id": self.space_id,
            "space_path": self.space_path,
            "brand_id": self.brand_id,
            "system_id": self.system_id,
            "stroke_points": [[float(x), float(y)] for x, y in self.stroke_points],
            "is_closed": bool(self.is_closed),
            "generated_track": _normalize_generated_track_metadata(self.generated_track),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SketchDocument:
        """Deserialize a ``.mssketch`` dictionary into a ``SketchDocument``."""
        raw_pts = data.get("stroke_points", [])
        pts: list[tuple[float, float]] = []
        if isinstance(raw_pts, list):
            for pt in raw_pts:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    pts.append((float(pt[0]), float(pt[1])))
        gen = data.get("generated_track")
        return cls(
            format_version=str(data.get("format_version", SKETCH_FORMAT_VERSION)),
            space_id=str(data.get("space_id", "")),
            space_path=str(data["space_path"]) if data.get("space_path") else None,
            brand_id=str(data.get("brand_id", "scalextric")),
            system_id=str(data.get("system_id", "scalextric_sport_132")),
            stroke_points=pts,
            is_closed=bool(data.get("is_closed", False)),
            generated_track=_normalize_generated_track_metadata(
                gen if isinstance(gen, dict) else None
            ),
        )


def get_sketches_dir() -> Path:
    """Return ``~/.moduslot/documents/sketches/``, creating it if needed."""
    sketches_dir = paths.get_documents_dir() / "sketches"
    sketches_dir.mkdir(parents=True, exist_ok=True)
    return sketches_dir


def save_sketch_document(doc: SketchDocument, target_path: Path) -> Path:
    """Write ``doc`` to ``target_path`` (ensuring ``.mssketch`` extension)."""
    out_path = target_path
    if out_path.suffix.lower() != SKETCH_FILE_EXTENSION:
        out_path = out_path.with_suffix(SKETCH_FILE_EXTENSION)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc.to_dict(), indent=2) + "\n", encoding="utf-8")
    return out_path


def load_sketch_document(path: Path) -> SketchDocument | None:
    """Load and parse a ``.mssketch`` JSON file, returning ``None`` on error."""
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    return SketchDocument.from_dict(raw)


class RecentSketchesManager:
    """Manages up to 10 most-recently-used ``.mssketch`` paths in ``ConfigManager``."""

    def __init__(self, config_manager: ConfigManager | None = None) -> None:
        self._cfg = config_manager

    def _config(self) -> ConfigManager:
        return self._cfg if self._cfg is not None else get_config_manager()

    def get_recent(self) -> list[Path]:
        """Return existing recent sketch paths in MRU order (pruning deleted files)."""
        raw = self._config().get("sketcher", "recent_sketches")
        if not isinstance(raw, list):
            return []
        valid: list[Path] = []
        seen: set[str] = set()
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                continue
            p = Path(item)
            key = str(p.resolve()) if p.exists() else item
            if p.is_file() and key not in seen:
                seen.add(key)
                valid.append(p)
        return valid[:MAX_RECENT_SKETCHES]

    def add_recent(self, path: Path) -> list[Path]:
        """Insert ``path`` at the front of the MRU list and persist to config."""
        resolved = str(path.resolve())
        current = [str(p.resolve()) for p in self.get_recent() if str(p.resolve()) != resolved]
        updated = [resolved, *current][:MAX_RECENT_SKETCHES]
        cfg = self._config()
        cfg.set("sketcher", "recent_sketches", updated)
        cfg.save_config(cfg.get_all())
        return [Path(p) for p in updated]

    def clear_recent(self) -> None:
        """Clear all recent sketch entries."""
        cfg = self._config()
        cfg.set("sketcher", "recent_sketches", [])
        cfg.save_config(cfg.get_all())
