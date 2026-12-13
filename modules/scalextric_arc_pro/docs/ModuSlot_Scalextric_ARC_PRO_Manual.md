# ModuSlot Scalextric ARC PRO Module Manual & Integration Reference (v1.0.0)

**Document Version**: `1.0.0`  
**Module ID**: `scalextric_arc_pro` (`ScalextricArcProModule`)  
**Type**: Headless Hardware Bridge (`has_view: false`, `service_dependencies: ["mqtt"]`)  
**Supported Hardware**: Scalextric ARC PRO Powerbase (`C8435`, BLE) & Virtual ARC PRO Devices

The **Scalextric ARC PRO** module (`scalextric_arc_pro`) bridges physical Scalextric ARC PRO powerbases over Bluetooth Low Energy (BLE) — as well as virtual ARC PRO units for offline testing — into ModuSlot's zero-knowledge event and I/O bus.

Downstream modules (such as `moduslot-race`, `track_designer`, and `iosimulator`) **must not import `modules.scalextric_arc_pro` directly**. Instead, integrate through **`IoDiscoveryRegistry`** (`self.context.io_registry`) and **`MqttService`** (`self.context.mqtt_service`).

---

## 1. Module Architecture & Lifecycle

* **Headless Service**: `get_view()` returns `None`; no left-sidebar icon is created. Configuration lives in **`Preferences -> Scalextric ARC PRO`** (`ArcProPreferencesWidget`) and the global status bar pill (`ArcProStatusBarWidget`).
* **Database**: Isolated SQLite database at `~/.moduslot/data/scalextric_arc_pro.db` (`configured_devices` table tracking `id`, `name`, `mac_address`, `firmware_version`, `enabled`, `is_virtual`, `last_connected_at`).
* **Reactive MQTT Dependency**:
  * Subscribes to `EventBus.mqtt_status_changed(str)`.
  * Never publishes before `mqtt_service.is_connected` is `True`.
  * Automatically starts when MQTT transitions to `"connected"` (if `scalextric_arc_pro.autostart` is enabled) and stops cleanly when MQTT transitions to `"disconnected"` or `"error"`.
  * On `teardown()` / `deactivate()`, clears all retained `IoDeviceManifest` entries on the broker.

### Service Control Methods (on `ScalextricArcProModule`)

| Method | Signature | Description |
| :--- | :--- | :--- |
| `is_service_running` | `() -> bool` | Returns `True` if the BLE driver service is active. |
| `start_service` | `() -> None` | Starts the background BLE worker and connects enabled physical devices (requires `mqtt_service.is_connected`). |
| `stop_service` | `() -> None` | Disconnects active BLE handles and halts the worker thread. |
| `toggle_service` | `() -> bool` | Toggles running state and returns the new `bool` state. |

> **Virtual Devices**: Virtual ARC PRO units (`is_virtual = True`) skip `bleak` BLE connections, work even without a host Bluetooth adapter or running BLE service, publish their `IoDeviceManifest` whenever `enabled = True` and MQTT is connected, and handle `track_power` commands in memory.

---

## 2. `IoDiscoveryRegistry` Contract (Recommended Integration Path)

Whenever `mqtt_service.is_connected` is `True`, `scalextric_arc_pro` publishes a retained `IoDeviceManifest` for every **enabled** device (`enabled = True`):

* **`module_id`**: `"scalextric_arc_pro"`
* **`device_id`**: Device primary key from `configured_devices` (e.g., `"arcpro_359bf834"`, `"arcpro_virtual_a1b2"`)
* **`device_name`**: User-configured device name (e.g., `"ARC PRO - 8F34"`, `"Virtual ARC PRO 1"`)
* **`hardware_type`**: `"scalextric_arc_pro"`

### Exposed `IoEndpoint`s

| `endpoint_id` | Label | `direction` | `kind` | Supported `commands` |
| :--- | :--- | :--- | :--- | :--- |
| `optical_lane_1` | `Optical Lap Sensor — Lane 1` | `"input"` | `"trigger"` | `—` |
| `optical_lane_2` | `Optical Lap Sensor — Lane 2` | `"input"` | `"trigger"` | `—` |
| `track_power` | `Track Power Relay` | `"output"` | `"relay"` | `["on", "off"]` |

* **Endpoint Key Format**: `scalextric_arc_pro/<device_id>/<endpoint_id>`
* Disabled or deleted devices immediately have their retained discovery manifest cleared via `IoDiscoveryRegistry.clear_device_manifest(...)`.

---

## 3. MQTT Topics & Payloads

### 3.1 Generic I/O Discovery & Control Topics

| Topic | Retain | Direction | Payload Schema |
| :--- | :--- | :--- | :--- |
| `moduslot/io/discovery/scalextric_arc_pro/<device_id>` | `true` | Published by `scalextric_arc_pro` | Serialized `IoDeviceManifest` JSON (cleared with `""` when disabled/offline) |
| `moduslot/io/event/scalextric_arc_pro/<device_id>/optical_lane_<1\|2>` | `false` | Published on lap trigger (or simulated via `iosimulator`) | `{"lane": 1, "lap_time_ms": 4820, "timestamp_ms": 1733443200000}` (simulated events include `"simulated": true, "source": "iosimulator"`) |
| `moduslot/io/command/scalextric_arc_pro/<device_id>/track_power` | `false` | Subscribed by `scalextric_arc_pro` | `{"state": "on"}` / `{"state": "off"}` or `{"power": true}` / `{"power": false}` |

### 3.2 Hardware Telemetry Topics (`moduslot/hardware/arcpro/...`)

In addition to generic `IoDiscoveryRegistry` events, `ArcProService` publishes raw hardware telemetry over `MqttService`:

| Topic | Payload / Purpose |
| :--- | :--- |
| `moduslot/hardware/arcpro/<device_id>/lap` | Optical lap timing trigger (`device_id`, `lane_id`, `lap_time_ms`, `timestamp`). |
| `moduslot/hardware/arcpro/<device_id>/controller/<controller_id>` | Wireless hand controller state (`device_id`, `controller_id`, `throttle_raw`, `brake_pressed`, `lane_change_pressed`). |
| `moduslot/hardware/arcpro/<device_id>/status` | Device connection/heartbeat status (guarded by `mqtt_service.is_connected`). |

> **Note for `moduslot-race`**: Prefer `IoDiscoveryRegistry` (`moduslot/io/event/...` and `moduslot/io/command/...`) for lap gates and track power so your module works seamlessly with **ARC PRO**, **`esp32_relay`**, **`iosimulator`**, and any third-party controller without hardware-specific coupling. Subscribe to `moduslot/hardware/arcpro/+/controller/+` when you specifically need wireless throttle, brake, or lane-change button telemetry.

---

## 4. Internal Qt Signals & Driver API (`ArcProService`)

Inside `modules/scalextric_arc_pro/service.py`, `ArcProService(QThread)` emits native Qt signals and exposes control methods:

### Signals

| Signal | Arguments | Triggered When |
| :--- | :--- | :--- |
| `lap_triggered` | `LapEvent(device_id, lane_id, lap_time_ms, timestamp)` | Optical track sensor detects a car crossing. |
| `controller_updated` | `ControllerEvent(device_id, controller_id, throttle_raw, brake_pressed, lane_change_pressed)` | Wireless controller packet received over BLE. |
| `connection_state_changed` | `(device_id: str, state: str)` | Device connects, disconnects, or enters error state. |
| `service_state_changed` | `(running: bool)` | BLE service starts or stops. |
| `adapter_status_changed` | `(is_available: bool, error_message: str)` | Host Bluetooth adapter health changes (`BluetoothAdapterChecker`). |

### Power Control Methods

* `set_track_power(device_id: str, enabled: bool) -> None`: Enables or cuts track power on the target physical or virtual powerbase.
* `set_lane_power_limit(device_id: str, lane_id: int, max_power_percent: int) -> None`: Sets per-lane maximum power limit.

---

## 5. `C8435` Dual-Mode Note (`analog` vs `digital`)

The Scalextric ARC PRO (`C8435`) powerbase can operate in either **Analog** or **Digital** mode. Do **not** infer race mode solely from the presence of `C8435` in `placed_pieces`:
* Read `metadata.track_mode` (`"analog"` | `"digital"`, default `"analog"`) and `metadata.flow_direction` (`"forward"` | `"reverse"`, default `"forward"`) from the track `.json` file.
* Read `io_nodes` from the track `.json` file to map logical track roles (`lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `power_relay`, etc.) to their `bound_endpoint` keys (e.g., `"scalextric_arc_pro/arcpro_359bf834/optical_lane_1"`).

---

## 6. Downstream Integration Example (`moduslot-race`)

```python
def initialize_io(self) -> None:
    io_registry = self.context.io_registry
    io_registry.devices_changed.connect(self._on_io_devices_changed)
    io_registry.io_event_received.connect(self._on_io_event)


def _on_io_event(self, endpoint_key: str, payload: dict) -> None:
    # Match against bound_endpoint from track_data.get("io_nodes", [])
    if endpoint_key in self._lap_gate_endpoints:
        lane = payload.get("lane")
        lap_time_ms = payload.get("lap_time_ms")
        self._record_lap(endpoint_key, lane, lap_time_ms)


def set_track_power(self, power_relay_endpoint: str, enabled: bool) -> bool:
    return self.context.io_registry.send_output_command(
        self.context.mqtt_service,
        power_relay_endpoint,
        {"state": "on" if enabled else "off"},
    )
```
