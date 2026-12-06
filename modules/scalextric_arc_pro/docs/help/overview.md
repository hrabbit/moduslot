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
- **Configured Devices List**: View paired ARC PRO powerbases, **Rename** devices for clarity, or **Remove Device** from the module's SQLite store.
- **`[ Add Powerbase... ]` (BLE Scan Dialog)**:
  - Scans nearby BLE peripherals and lists signal strength (**RSSI**) and hardware addresses.
  - Automatically excludes already-configured MAC addresses and provides a **`Refresh / Rescan`** button to discover newly powered-on powerbases.
