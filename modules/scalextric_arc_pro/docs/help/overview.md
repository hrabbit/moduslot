# Scalextric ARC PRO Hardware Bridge & BLE Setup

The **Scalextric ARC PRO** module is a headless Bluetooth Low Energy (BLE) hardware bridge that connects to Scalextric ARC PRO powerbases and relays real-time lap and telemetry packets over ModuSlot's embedded MQTT broker.

## Headless Architecture & Status Bar Telemetry Pill

- Because this module declares `has_view: false` in `module.json`, it does not occupy a tab in the Left Navigation Sidebar—instead, it runs continuously on an isolated background `QThread` and mounts a **global Status Bar telemetry pill**.
- **4-State LED & Tooltip**:
  - **Green (Online)**: Connected to a configured ARC PRO powerbase and publishing MQTT telemetry.
  - **Orange (Connecting)**: Scanning or establishing a BLE GATT connection.
  - **Gray (Offline)**: Service stopped or waiting for MQTT broker connection (`service_dependencies: ["mqtt"]`).
  - **Red (Adapter Missing)**: No usable Bluetooth adapter detected on the host.
- **Interactive Controls**: Left-click the status bar pill to toggle the BLE service, or right-click for **Start Service / Stop Service** and **Configure ARC PRO...**.

## Preferences (`Preferences → Scalextric ARC PRO`)

- **Bluetooth Adapter Health Warning Banner**: Alerts you immediately if the system Bluetooth adapter is unavailable or powered off.
- **Startup Autostart (`scalextric_arc_pro.autostart`)**: Automatically starts the BLE bridge whenever the MQTT broker reaches the `"connected"` state.
- **Configured Devices List**: View paired real and virtual ARC PRO powerbases, toggle each device's **Enabled** checkbox, **Rename** devices for clarity, or **Remove Device** from the module's SQLite store.
  - Disabling a device immediately disconnects its BLE link (if real), excludes it from Status Bar health counts, and clears its retained Message service (MQTT) discovery manifest so it no longer appears in **Track Designer** or **IO Simulator**.
- **`Configured Powerbases`** (top action row above the list):
  - **`Add Powerbase...`**: Opens the BLE scan dialog listing nearby peripherals with signal strength (**RSSI**) and hardware addresses, excluding already-configured MAC addresses, with a **`Refresh / Rescan`** button.
  - **`+ Add Virtual Device`**: Available directly above the **Configured Powerbases** list alongside `Add Powerbase...` (even when no host Bluetooth adapter is present) to create a **Virtual ARC PRO** powerbase immediately for offline desk testing with **IO Simulator** and **Track Designer**. Virtual devices skip BLE connections, advertise `optical_lane_1`, `optical_lane_2`, and `track_power` over the Message service (MQTT) when enabled, and track power commands in memory.

## Automatic Message service (MQTT) I/O Discovery & Track Designer Bindings

Once the embedded Message service is connected, each configured ARC PRO powerbase automatically publishes a retained `IoDeviceManifest` on `moduslot/io/discovery/scalextric_arc_pro/<device_id>` advertising:

- **`optical_lane_1`** (`input`) — Optical Lap Sensor for Lane 1 (`moduslot/io/event/scalextric_arc_pro/<device_id>/optical_lane_1`).
- **`optical_lane_2`** (`input`) — Optical Lap Sensor for Lane 2 (`moduslot/io/event/scalextric_arc_pro/<device_id>/optical_lane_2`).
- **`track_power`** (`output`) — Track Power Relay (`on` / `off` via `moduslot/io/command/scalextric_arc_pro/<device_id>/track_power`).

These endpoints appear automatically in **Track Designer**'s I/O Marker Inspector and in the **IO Simulator**'s External Registered Devices panel.

