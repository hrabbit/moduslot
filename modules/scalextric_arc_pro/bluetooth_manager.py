"""Host Bluetooth Low Energy adapter health checker for Scalextric ARC PRO."""

from __future__ import annotations

import asyncio
import importlib
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from slotforge.core.logger import get_logger

_logger = get_logger("modules.scalextric_arc_pro.bluetooth")

MISSING_ADAPTER_WARNING = (
    "⚠️ A Bluetooth adapter must be present on this system to activate and "
    "configure the Scalextric ARC PRO module."
)

AdapterProbeFn = Callable[[], tuple[bool, str]]


def _probe_linux_sysfs_bluetooth() -> tuple[bool, str] | None:
    """Check ``/sys/class/bluetooth`` on Linux for any powered/present HCI adapter."""
    if not sys.platform.startswith("linux"):
        return None
    bt_dir = Path("/sys/class/bluetooth")
    if not bt_dir.is_dir():
        return (False, "No Bluetooth hardware adapter detected on this system.")
    adapters = [p for p in bt_dir.iterdir() if p.name.startswith("hci")]
    if not adapters:
        return (False, "No Bluetooth hardware adapter detected on this system.")
    return (True, "")


def _probe_qt_bluetooth() -> tuple[bool, str] | None:
    """Query Qt6 Bluetooth ``QBluetoothLocalDevice`` when available."""
    try:
        qt_bt = importlib.import_module("PySide6.QtBluetooth")
    except ImportError:
        return None

    local_device_cls = getattr(qt_bt, "QBluetoothLocalDevice", None)
    if local_device_cls is None:
        return None

    try:
        devices = local_device_cls.allDevices()
        if not devices:
            return (False, "No Bluetooth adapter found.")
        for info in devices:
            device = local_device_cls(info.address())
            if device.isValid() and device.hostMode() != local_device_cls.HostMode.HostPoweredOff:
                return (True, "")
        return (False, "Bluetooth adapter is present but powered off.")
    except Exception as exc:  # pragma: no cover - platform-specific QtBluetooth errors
        _logger.debug("QtBluetooth adapter probe failed: %s", exc)
        return None


def _probe_bleak_adapter() -> tuple[bool, str] | None:
    """Probe BLE host radio availability via ``bleak`` when installed."""
    try:
        bleak_mod = importlib.import_module("bleak")
    except ImportError:
        return None

    scanner_cls = getattr(bleak_mod, "BleakScanner", None)
    if scanner_cls is None:
        return None

    async def _quick_probe() -> None:
        scanner = scanner_cls()
        await scanner.start()
        await scanner.stop()

    try:
        asyncio.run(_quick_probe())
        return (True, "")
    except Exception as exc:
        return (False, f"Bluetooth adapter unavailable: {exc}")


def default_adapter_probe() -> tuple[bool, str]:
    """Check whether at least one powered-on Bluetooth radio is available on the host."""
    qt_result = _probe_qt_bluetooth()
    if qt_result is not None:
        return qt_result

    bleak_result = _probe_bleak_adapter()
    if bleak_result is not None:
        return bleak_result

    sysfs_result = _probe_linux_sysfs_bluetooth()
    if sysfs_result is not None:
        return sysfs_result

    return (
        False,
        "Bluetooth support requires a host BLE adapter and the 'bleak' package.",
    )


class BluetoothAdapterChecker(QObject):
    """Monitors host Bluetooth radio health and emits availability status updates."""

    adapter_status_changed = Signal(bool, str)

    def __init__(
        self,
        probe_fn: AdapterProbeFn | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._probe_fn: AdapterProbeFn = probe_fn if probe_fn is not None else default_adapter_probe
        self._is_available: bool = False
        self._error_message: str = ""

    @property
    def is_available(self) -> bool:
        """Return True if the last health check detected a powered-on Bluetooth adapter."""
        return self._is_available

    @property
    def error_message(self) -> str:
        """Return the last adapter error message, or empty string when healthy."""
        return self._error_message

    def set_probe_fn(self, probe_fn: AdapterProbeFn) -> None:
        """Replace the underlying adapter probe callable (useful for testing)."""
        self._probe_fn = probe_fn

    def check_adapter(self) -> tuple[bool, str]:
        """Run the host Bluetooth adapter health check and emit ``adapter_status_changed``."""
        try:
            available, error_message = self._probe_fn()
        except Exception as exc:
            _logger.warning("Bluetooth adapter health check raised an error: %s", exc)
            available = False
            error_message = str(exc)

        self._is_available = bool(available)
        self._error_message = "" if self._is_available else (error_message or "Adapter unavailable")
        self.adapter_status_changed.emit(self._is_available, self._error_message)
        return (self._is_available, self._error_message)
