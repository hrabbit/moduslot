"""Global Status Bar pill widget for opening the ESP32 IO Simulator."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QPushButton, QWidget


class IoSimulatorStatusBarWidget(QPushButton):
    """Clickable status bar pill ``[ ESP32 Sim ]`` launching the modeless simulator window."""

    def __init__(
        self,
        on_open_requested: Callable[[], object],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("IO Simulator", parent)
        self.setObjectName("IoSimulatorStatusBarPill")
        self.setProperty("statusPill", True)
        self.setToolTip("Open IO Simulator window")
        self.setFlat(False)
        self.clicked.connect(lambda: on_open_requested())
