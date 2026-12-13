# ModuSlot Carrera Digital Module Manual & Integration Reference (v1.0.0)

**Document Version**: `1.0.0`  
**Module ID**: `carrera_digital` (`CarreraDigitalModule`)  
**Type**: Headless Hardware Bridge (`has_view: false`, `service_dependencies: ["mqtt"]`)  
**Supported Hardware**: Carrera® DIGITAL 124/132 Control Unit (USB Serial & AppConnect® BLE via `carreralib`) & Virtual Carrera CU

The **Carrera Digital** module (`carrera_digital`) bridges physical Carrera® DIGITAL 124/132 Control Units — as well as virtual Control Units for offline testing — into ModuSlot's zero-knowledge event and I/O bus.

Downstream modules (such as `moduslot-race`, `track_designer`, and `iosimulator`) **must not import `modules.carrera_digital` directly**. Instead, integrate through **`IoDiscoveryRegistry`** (`self.context.io_registry`) and **`MqttService`** (`self.context.mqtt_service`).

---

## 1. Module Architecture & Lifecycle

* **Headless Service**: `get_view()` returns `None`; no left-sidebar tab is created. Configuration lives in **`Preferences -> Carrera Digital`** (`CarreraPreferencesWidget`) and the global status bar pill (`CarreraStatusBarWidget`).
* **Transport & Multi-Device Discovery**:
  * Uses `carreralib.ControlUnit(device_path)` for both USB Serial and Carrera AppConnect® Bluetooth LE connections (`carreralib` wraps `bleak` to handle `$`-terminated AppConnect® BLE framing and `BleakThread` asyncio isolation across Linux BlueZ, Windows WinRT, and macOS CoreBluetooth).
  * `CarreraScanDialog` discovers **all** nearby AppConnect® Control Units via `bleak.BleakScanner.discover()` (matching `device.name == "Control_Unit"` or GATT Service UUID `39df7777-b1b4-b90b-57f1-7144ae4e4a6a`) alongside USB serial ports, deduplicating case-insensitively and excluding already-configured paths.
  * **Pairing Guidance**: Leave the AppConnect® Bluetooth dongle **unpaired** in Windows/Linux OS Bluetooth settings before scanning; manually pairing it at the OS level can prevent `bleak` from opening a direct BLE GATT connection.
* **Database**: Isolated SQLite database at `~/.moduslot/data/carrera_digital.db` (`configured_carrera_devices` table tracking `id`, `name`, `device_path`, `transport_type`, `firmware_version`, `enabled`, `is_virtual`, `last_connected_at`).
* **Reactive MQTT Dependency**:
  * Subscribes to `EventBus.mqtt_status_changed(str)`.
  * Never publishes before `mqtt_service.is_connected` is `True`.
  * Automatically starts when MQTT transitions to `"connected"` (if `carrera_digital.autostart` is enabled) and stops cleanly when MQTT transitions to `"disconnected"` or `"error"`.
  * On `teardown()` / `deactivate()`, clears all retained `IoDeviceManifest` entries on the broker.

---

## 2. `IoDiscoveryRegistry` Contract (Recommended Integration Path)

Whenever `mqtt_service.is_connected` is `True`, `carrera_digital` publishes a retained `IoDeviceManifest` for every **enabled** device (`enabled = True`):

* **`module_id`**: `"carrera_digital"`
* **`device_id`**: Device primary key from `configured_carrera_devices` (e.g., `"carrera_a1b2c3d4"`, `"carrera_virtual_123456"`)
* **`device_name`**: User-configured device name
* **`hardware_type`**: `"carrera_digital"`

### Exposed `IoEndpoint`s

| `endpoint_id` | Label | `direction` | `kind` | Supported `commands` |
| :--- | :--- | :--- | :--- | :--- |
| `sf_gate` | `Start / Finish Gate (Sector 1)` | `"input"` | `"trigger"` | `—` |
| `check_lane_1` | `Check Lane 1 (Sector 2)` | `"input"` | `"trigger"` | `—` |
| `check_lane_2` | `Check Lane 2 (Sector 3)` | `"input"` | `"trigger"` | `—` |
| `pit_entry` | `Pit Lane Entry` | `"input"` | `"trigger"` | `—` |
| `pit_exit` | `Pit Lane Exit` | `"input"` | `"trigger"` | `—` |
| `start_lights` | `Start Lights` | `"output"` | `"lights"` | `["start", "reset"]` |
| `race_control` | `Race Control` | `"output"` | `"race_control"` | `["start", "pause", "reset"]` |
| `car_control` | `Car Control` | `"output"` | `"car_control"` | `["set_speed", "set_brake", "set_fuel"]` |
| `position_tower` | `Position Tower` | `"output"` | `"display"` | `["set_pos", "set_lap", "clear"]` |

---

## 3. MQTT Topics & Payloads

### 3.1 Generic I/O Discovery & Control Topics

| Topic | Retain | Direction | Payload Schema |
| :--- | :--- | :--- | :--- |
| `moduslot/io/discovery/carrera_digital/<device_id>` | `true` | Published | Serialized `IoDeviceManifest` JSON (cleared with `""` when disabled/offline) |
| `moduslot/io/event/carrera_digital/<device_id>/<sf_gate\|check_lane_1\|check_lane_2>` | `false` | Published | `{"address": 0..7, "sector": 1..3, "timestamp_ms": <int>}` (`6` = autonomous, `7` = pace car) |
| `moduslot/io/event/carrera_digital/<device_id>/<pit_entry\|pit_exit>` | `false` | Published | `{"address": 0..7, "timestamp_ms": <int>}` |
| `moduslot/io/command/carrera_digital/<device_id>/race_control` | `false` | Subscribed | `{"command": "start" \| "pause" \| "reset"}` |
| `moduslot/io/command/carrera_digital/<device_id>/start_lights` | `false` | Subscribed | `{"command": "start" \| "reset"}` |
| `moduslot/io/command/carrera_digital/<device_id>/car_control` | `false` | Subscribed | `{"command": "set_speed" \| "set_brake" \| "set_fuel", "address": 0..7, "value": 0..15}` |
| `moduslot/io/command/carrera_digital/<device_id>/position_tower` | `false` | Subscribed | `{"command": "set_pos", "address": 0..7, "position": 1..8}`, `{"command": "set_lap", "value": <int>}`, or `{"command": "clear"}` |

### 3.2 Raw Hardware Telemetry Topics

| Topic | Payload / Purpose |
| :--- | :--- |
| `moduslot/hardware/carrera/<device_id>/timer` | Raw `ControlUnit.Timer` (`device_id`, `address`, `timestamp_ms`, `sector`). |
| `moduslot/hardware/carrera/<device_id>/status` | Raw `ControlUnit.Status` snapshot (`fuel`, `start`, `mode`, `pit`, `display`, `flags`: `FUEL_MODE`, `REAL_MODE`, `PIT_LANE_MODE`, `LAP_COUNTER_MODE`). |
