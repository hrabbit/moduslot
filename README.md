# ModuSlot

**ModuSlot** is a modular desktop application platform for slot car track design, parts & inventory management, hardware telemetry, and race control, built with Python 3 and PySide6 (Qt).

## Architecture Highlights

- **Zero-Knowledge Microkernel**: Functional domains (`dashboard`, `parts_manager`, `spaces`, `track_designer`, `sketcher`, `inventory`, `scalextric_arc_pro`, `carrera_digital`, `esp32_relay`, `iosimulator`) load dynamically via `module.json` manifests with zero hardcoded host imports.
- **Engine / View Decoupling**: Background `BaseEngine` services execute in isolated worker `QThread`s while `BaseView` canvases remain responsive in the GUI thread.
- **Dual Event Topology**: Thread-safe Qt Signals/Slots (`EventBus`) for UI events and an embedded MQTT broker (`MqttService` + `IoDiscoveryRegistry`) for hardware I/O and telemetry.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m moduslot
```

## License

ModuSlot is free software licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.

- Full license text: [`LICENSE`](LICENSE)
- Copyright & third-party component notices: [`COPYRIGHT`](COPYRIGHT)
- **Independent Modules (`ModuSlot Module Interface Exception`)**: Third-party modules integrating strictly through ModuSlot's documented public Module API may be distributed under terms of their author's choice, subject to the conditions in [`LICENSE-EXCEPTION`](LICENSE-EXCEPTION) and the license terms of any external libraries they use.
