# Getting Started with ModuSlot

Welcome to **ModuSlot**, a modular desktop workbench for slot car track design, room planning, catalog management, and hardware telemetry.

## Workbench Layout

- **Left Navigation Sidebar**: Switch between installed modules non-destructively—background engines continue running while you navigate.
- **Top Button Bar**: Contextual actions for the currently active module.
- **Central Workspace**: The primary canvas or view for the active module.
- **Right Properties Dock**: Context-sensitive inspector and properties for the active selection.
- **Status Bar**: Active module indicator, MQTT broker status, and global hardware status widgets.

## User Workspace (`~/.moduslot/`)

ModuSlot stores your personal data cleanly under `~/.moduslot/`:

- `config.json` — Global and per-module preferences.
- `documents/` — Saved track layouts, room spaces, and project files.
- `data/` — Isolated per-module SQLite databases (WAL mode).
- `modules/` — Third-party modules installed locally.
- `logs/moduslot.log` — Rotating diagnostic log file.

See also: [Modules & Preferences](02_modules_and_preferences.md) and [Shortcuts & Troubleshooting](03_shortcuts_and_troubleshooting.md).
