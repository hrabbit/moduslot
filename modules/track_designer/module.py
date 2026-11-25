"""Microkernel entry point for the Track Designer reference module."""

from __future__ import annotations

from modules.track_designer.engine import TrackDesignerEngine
from modules.track_designer.view import TrackDesignerView
from slotforge.modules.base import BaseEngine, BaseModule, BaseView


class TrackDesignerModule(BaseModule):
    """Reference SlotForge module demonstrating Engine/View decoupling."""

    def create_engine(self) -> BaseEngine:
        """Instantiate the background ``TrackDesignerEngine``."""
        return TrackDesignerEngine()

    def create_view(self, engine: BaseEngine) -> BaseView:
        """Instantiate the 2D ``TrackDesignerView`` wired to ``engine``."""
        if not isinstance(engine, TrackDesignerEngine):
            msg = f"Expected TrackDesignerEngine, got {type(engine).__name__}."
            raise TypeError(msg)
        return TrackDesignerView(engine=engine)
