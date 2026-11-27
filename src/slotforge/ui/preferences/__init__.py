"""Vertical-sidebar Preferences dialog and configuration panels for SlotForge."""

from slotforge.ui.preferences.dialog import PreferencesDialog
from slotforge.ui.preferences.general_tab import GeneralTab
from slotforge.ui.preferences.modules_tab import ModulesTab
from slotforge.ui.preferences.mqtt_tab import MqttTab

__all__ = [
    "GeneralTab",
    "ModulesTab",
    "MqttTab",
    "PreferencesDialog",
]
