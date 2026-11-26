"""Microkernel entry point for the Track Designer reference module."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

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

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return the Track Properties panel for the shell side dock."""
        if isinstance(self._view, TrackDesignerView):
            return ("Track Properties", self._view.properties_panel)
        return ("", None)
