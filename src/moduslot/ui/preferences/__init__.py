"""Vertical-sidebar Preferences dialog and configuration panels for ModuSlot."""

from moduslot.ui.preferences.dialog import PreferencesDialog
from moduslot.ui.preferences.general_tab import GeneralTab
from moduslot.ui.preferences.modules_tab import ModulesTab
from moduslot.ui.preferences.mqtt_tab import MqttTab

__all__ = [
    "GeneralTab",
    "ModulesTab",
    "MqttTab",
    "PreferencesDialog",
]
