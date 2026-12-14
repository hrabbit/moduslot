# Getting Started — Workbench Tour & Workspace Layout

Welcome to **ModuSlot**, a modular desktop slot car workbench built on a zero-knowledge microkernel architecture. Each functional capability—room planning, parts cataloging, CAD track design, freehand sketching, physical inventory, and hardware bridges—operates as an isolated module mounted into a unified 6-zone desktop shell.

## Window Anatomy

![ModuSlot main workbench window showing the 6-zone desktop shell](images/main-workbench.png)

*Figure 1: The ModuSlot desktop shell showing the top menu bar, contextual toolbar, left navigation rail, central workspace, right properties dock, and persistent status bar.*

1. **Top Menu Bar**: Static top-level menus (**File**, **Edit**, **View**, **Tools**, **Help**) that dynamically inject contextual actions for the active module. See [Menus, Shortcuts & Help Browser](moduslot-help://menus_and_shortcuts).
2. **Left Navigation Sidebar (`56px` Rail)**: Vertical icon bar anchored by **Dashboard** at the top, followed by all enabled visual modules with a 3px electric-blue active indicator strip. Switching modules is non-destructive—background worker engines continue running uninterrupted.
3. **Single-Row Context-Sensitive Top Toolbar / Ribbon**: Automatically swaps to display the active module's actions and widgets. Supports configurable display modes (**Icons + Text**, **Icons Only**, **Compact**) via right-click context menu or Preferences.
4. **Central Workspace (`QStackedWidget`)**: Renders the active module's visual canvas while preserving pan, zoom, selection state, undo/redo stacks, and unsaved document edits across tab switches.
5. **Right-Hand Properties Dock (`QDockWidget`)**: Displays context-sensitive inspection and editing controls for the active module. Automatically hides when a module returns `("", None)` from `get_dock_panel()`.
6. **Persistent Status Bar**: Shows the active module chip, global hardware/MQTT status indicators, and module-contributed telemetry or coordinate/unit readouts.
7. **Non-Blocking Toast Notifications**: Floating top-right alerts (`info`, `success`, `warning`, `error`) for save confirmations, hardware state changes, and background warnings without interrupting active canvas workflows.

## User Runtime Directory (`~/.moduslot/`)

ModuSlot isolates all user data, configuration, databases, and plugins inside `~/.moduslot/` (overridable via `MODUSLOT_HOME` or `--config-dir`):

| Path | Purpose |
| --- | --- |
| `config.json` | Global application preferences and per-module configuration namespaces. |
| `modules/` | User-installed and symlinked third-party ModuSlot modules. |
| `data/<module_id>.db` | Isolated per-module SQLite databases operating in Write-Ahead Logging (`WAL`) mode. |
| `documents/` | Saved project documents organized into `spaces/`, `tracks/`, and `sketches/`. |
| `catalog/` | Custom user track catalog overlay (`brands/`, `systems/`, `parts/`, `assemblies/`, `sets/`). |
| `venv/` | Managed runtime Python virtual environment provisioned by `VenvManager` for module `python_dependencies`. |
| `languages/` | User translation override dictionaries (`<lang>/overrides.json`). |
| `themes/` | Custom user QSS stylesheets (`*.qss`). |
| `exports/` | Exported inventory CSV/JSON reports and blueprint deliverables. |
| `logs/moduslot.log` | Rotating diagnostic log file for troubleshooting. |

See also: [Preferences Dialog Reference](moduslot-help://preferences_reference) and [CLI Commands, Environment Variables & Troubleshooting](moduslot-help://cli_and_troubleshooting).
