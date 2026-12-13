# Carrera Digital Hardware Bridge

The **Carrera Digital** module (`carrera_digital`) is a headless hardware bridge (`has_view: false`) for **Carrera® DIGITAL 124 / 132 Control Units** via USB Serial, AppConnect® Bluetooth, or Virtual CU simulation.

## Connecting Control Units

Open **Edit → ModuSlot Preferences → Carrera Digital** (or right-click the **Carrera Digital** status bar pill and choose **Configure Carrera Digital...**):

- **CU Service Active**: Toggles the live background `ControlUnit` polling service (`Running` / `Stopped (Offline)`).
- **Auto-start CU service when ModuSlot launches** (`carrera_digital.autostart`): Automatically starts the service when the Message service (MQTT) comes online.
- **`+ Add Control Unit...`** (enabled while the CU Service is running): Discovers USB Serial ports (`/dev/ttyUSB*`, `COM*`) and **all** nearby Carrera AppConnect® Bluetooth LE Control Units via `bleak` (`Control_Unit` / GATT Service UUID `39df7777-b1b4-b90b-57f1-7144ae4e4a6a`), deduplicating results and excluding already-configured paths. You can also enter a serial port or BLE MAC/UUID manually.
- **AppConnect® BLE Pairing Guidance**: `carrera_digital` uses `carreralib` + `bleak` for direct cross-platform Bluetooth LE GATT connections (Linux BlueZ, Windows WinRT, macOS CoreBluetooth). Leave the AppConnect® dongle **unpaired** in Windows/Linux OS Bluetooth settings before scanning; manually pairing it in the OS can interfere with direct BLE connections.
- **`+ Add Virtual CU`** (always enabled): Adds a virtual Carrera Control Unit (`virtual://...`) for offline/desk testing with **IO Simulator** and **Track Designer**.
- **Per-Device Enable / Disable**: Toggle individual Control Units on or off, rename them, or remove them. Enabling a device publishes its retained `IoDeviceManifest`; disabling or removing it clears the manifest immediately.

## Exposed I/O Endpoints (`IoDiscoveryRegistry`)

Each enabled Control Unit advertises standardized input and output endpoints under `carrera_digital/<device_id>/<endpoint_id>`:

- **Inputs (`direction: "input"`, `kind: "trigger"`)**:
  - `sf_gate` — Start / Finish Gate (Sector 1)
  - `check_lane_1` — Check Lane 1 (Sector 2)
  - `check_lane_2` — Check Lane 2 (Sector 3)
  - `pit_entry` — Pit Lane Entry (triggered on `Status.pit` `False → True` transitions)
  - `pit_exit` — Pit Lane Exit (triggered on `Status.pit` `True → False` transitions)
- **Outputs (`direction: "output"`)**:
  - `start_lights` (`kind: "lights"`): `["start", "reset"]`
  - `race_control` (`kind: "race_control"`): `["start", "pause", "reset"]`
  - `car_control` (`kind: "car_control"`): `["set_speed", "set_brake", "set_fuel"]` (`address: 0..7`, `value: 0..15`)
  - `position_tower` (`kind: "display"`): `["set_pos", "set_lap", "clear"]`
