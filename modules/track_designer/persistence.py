"""Document serializer facade for Track Designer circuit graphs and I/O markers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from modules.track_designer.models import TrackCircuitGraph


class TrackSerializer:
    """Backward-compatible JSON serializer for ``TrackCircuitGraph`` (including ``io_nodes``)."""

    @staticmethod
    def to_dict(graph: TrackCircuitGraph) -> dict[str, Any]:
        """Serialize ``graph`` into a JSON-compatible dictionary."""
        return graph.to_dict()

    @staticmethod
    def from_dict(data: dict[str, Any]) -> TrackCircuitGraph:
        """Deserialize a ``TrackCircuitGraph`` from ``data``, defaulting ``io_nodes`` to ``[]``."""
        return TrackCircuitGraph.from_dict(data)

    @staticmethod
    def save(graph: TrackCircuitGraph, path: Path) -> None:
        """Write ``graph`` as UTF-8 JSON to ``path``."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(graph.to_dict(), indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def load(path: Path) -> TrackCircuitGraph:
        """Load a ``TrackCircuitGraph`` from a JSON file at ``path``."""
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            msg = f"Invalid track document root in {path}"
            raise ValueError(msg)
        return TrackCircuitGraph.from_dict(raw)
