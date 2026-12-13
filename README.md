# ModuSlot

**A modular, zero-knowledge desktop workbench for slot car track design, collection management, and hardware telemetry.**

ModuSlot is built as an extensible microkernel application in Python and Qt 6 (PySide6). Rather than hardcoding features into a monolith, every workspace, hardware bridge, and utility operates as an isolated module behind a clean `Module API v1.0.0` contract—communicating over an internal `EventBus`, an embedded MQTT broker, and a standardized I/O Discovery Registry.

---

## Key Features

### Track Design, Space Planning & Collection Management
* **Parts Manager (`parts_manager`)**: Canonical multi-brand, multi-scale track piece catalog (Scalextric, Carrera, AFX, Ninco, Policar, etc.) with layered geometry definitions and user catalog overlays.
* **Inventory (`inventory`)**: Track your physical collection of straights, curves, crossovers, borders, and powerbases with quick quantity controls and filtered CSV/JSON exports.
* **Spaces (`spaces`)**: Define room, table, and baseboard boundaries to use as live scale underlays when designing track layouts.
* **Track Designer (`track_designer`)**: 2D CAD layout editor featuring terminal-level snapping, reachability/gap highlighting, analog & digital track modes, flow-direction indicators, measurement ruler, and piece-level logical I/O sensor/actuator markers.
* **Dashboard (`dashboard`)**: Modular overview of recent tracks, spaces, and quick-launch widgets.

### Hardware Bridges & Standardized I/O Discovery
* **Zero-Knowledge I/O (`IoDiscoveryRegistry` + Embedded MQTT)**: Hardware bridges and consumers never import each other directly. Devices advertise inputs (lap gates, sector sensors, pit entry/exit) and outputs (start lights, flag indicators, power relays, car/race controls) dynamically over MQTT.
* **Carrera Digital (`carrera_digital`)**: Headless bridge for Carrera® DIGITAL 124/132 Control Units over USB Serial, Carrera AppConnect® Bluetooth LE (via `carreralib` + `bleak`), or Virtual CU.
* **Scalextric ARC PRO (`scalextric_arc_pro`)**: Headless BLE and Virtual Powerbase bridge.
* **ESP32 Relay (`esp32_relay`)**: Headless MQTT bridge for custom ESP32 track sensors, start gantries, sector flags, and power relays.
* **I/O Simulator (`iosimulator`)**: Dynamic pop-out test window for triggering simulated sensor events and inspecting live output commands across any registered hardware or virtual device.

### Extensible Plugin Architecture
* **Isolated Runtime (`~/.moduslot/`)**: Per-module SQLite databases (WAL mode), shared runtime dependency `venv`, user themes (`.qss`), translation overrides, and rotating logs.
* **CLI Module Scaffolder**: Bootstrap standalone third-party plugin repositories in seconds with `python -m moduslot init-module <module_id>`.
* **Integrated Help Browser (`F1`)**: Searchable, theme-aware help window that automatically discovers core docs and module-contributed `docs/help.json` topics.

---

## Requirements

* **Python**: `3.11` or newer
* **OS**: Linux, Windows, or macOS
* **Optional Hardware**:
  * Carrera® DIGITAL 124/132 Control Unit (USB cable or AppConnect® BLE)
  * Scalextric ARC PRO Powerbase (BLE)
  * ESP32 / custom MQTT track controllers

---

## Installation

### 1. Clone the Repository
```bash
git clone https://github.com/hrabbit/moduslot.git
cd moduslot
```

### 2. Create a Virtual Environment & Install
```bash
python3 -m venv .venv
source .venv/bin/activate        # On Windows: .venv\Scripts\activate

pip install --upgrade pip
pip install -e ".[dev]"          # Use `pip install -e .` for runtime-only install
```

### 3. Launch ModuSlot
```bash
python -m moduslot
```
*(Or run `moduslot` directly if your virtual environment's `bin/` directory is active.)*

> **Note on Module Dependencies**: Hardware modules declare their PyPI requirements (such as `carreralib` or `bleak`) in their `module.json` manifests. On startup, ModuSlot's `VenvManager` automatically provisions missing runtime dependencies into `~/.moduslot/venv/`.

---

## Runtime Directory Layout (`~/.moduslot/`)

ModuSlot keeps all mutable user data separate from the application source tree:

```text
~/.moduslot/
├── config.json         # Application & module preferences
├── data/               # Isolated per-module SQLite databases (*.db)
├── documents/          # Saved tracks and spaces
├── modules/            # Third-party plugins (copied or symlinked)
├── venv/               # Auto-provisioned runtime dependencies for modules
├── languages/          # User i18n overrides
├── themes/             # Custom QSS stylesheets
├── exports/            # CSV, JSON, and PDF exports
└── logs/               # moduslot.log
```

---

## Developing Third-Party Modules

ModuSlot supports standalone external plugins without modifying the core repository.

1. **Scaffold a new module workspace**:
   ```bash
   python -m moduslot init-module my_plugin --dir ~/dev/moduslot-my-plugin --symlink
   ```
   *(Pass `--no-view` for headless background or hardware-bridge modules.)*

2. **Read the bundled SDK references** (copied into your new workspace's `docs/` folder, or available in this repository under `docs/`):
   * `docs/ModuSlot_Module_Developer_Handbook.md` — `Module API v1.0.0`, lifecycle, theming, i18n, and storage.
   * `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md` — Standalone repo layout, testing, and smoke-test setup.
   * `docs/ModuSlot_IO_Discovery_Contract.md` — `IoDeviceManifest`, `IoEndpoint` taxonomy, and MQTT I/O topics.

---

## Running Tests & Linting

```bash
ruff check .
ruff format --check .
QT_QPA_PLATFORM=offscreen pytest
```

---

## License

ModuSlot is free software licensed under the **GNU General Public License v3.0 or later (`GPL-3.0-or-later`)** — see the [`LICENSE`](LICENSE) file for the full license text and [`COPYRIGHT`](COPYRIGHT) for copyright and third-party component notices.

### Third-Party Modules (`LICENSE-EXCEPTION`)
Independent ModuSlot modules ("Plugins") that communicate strictly through ModuSlot's documented public Module API (`BaseModule`, `ModuleContext`, `EventBus`, `MqttService`, and `IoDiscoveryRegistry`) are granted an additional permission under GPLv3 Section 7 — see [`LICENSE-EXCEPTION`](LICENSE-EXCEPTION) — allowing module authors to choose their own license terms, provided they comply with the GPLv3 for ModuSlot itself and with the licenses of any external libraries their module uses.
