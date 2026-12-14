"""ModuSlot modular desktop slot car suite."""

from moduslot.core.version import get_app_version

__version__ = get_app_version()
MODUSLOT_VERSION = __version__

__all__ = ["__version__", "MODUSLOT_VERSION", "get_app_version"]
