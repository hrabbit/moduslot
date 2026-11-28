"""Backward-compatible re-export of ``TrackPropertiesDock`` as ``TrackPropertiesPanel``."""

from __future__ import annotations

from modules.track_designer.dock import TrackPropertiesDock

TrackPropertiesPanel = TrackPropertiesDock

__all__ = ["TrackPropertiesDock", "TrackPropertiesPanel"]
