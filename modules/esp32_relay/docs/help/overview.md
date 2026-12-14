# ESP32 Relay Overview & Configuration

The **ESP32 Relay** (`esp32_relay`) is a headless hardware bridge module (`has_view: false`, `service_dependencies: ["mqtt"]`) that manages real and virtual ESP32 track controllers over the **Message service (MQTT)**.

## Status Bar Control (`ESP32 Relay`)

- Click the unified **`ESP32 Relay`** status bar button to start or stop the relay bridge.
- Right-click the button to open the quick context menu (**Start/Stop Service**, **Configure ESP32 Relay...**).
- The button is only visible while the `esp32_relay` module is enabled in **Preferences → Installed Modules**.

## Preferences (`Preferences → ESP32 Relay`)

![ESP32 Relay Preferences pane showing configured devices and inline device details](images/preferences-esp32-relay.png)

*Figure 1: The `Preferences → ESP32 Relay` pane showing `+ Add ESP32 Device...`, `+ Add Virtual Device`, the configured controller list, and the `Device Details` inspector.*

- **`Configured ESP32s`**:
  - **`+ Add ESP32 Device...`**: Located above the device list; registers a physical MQTT-bridged ESP32 controller with a display name and topic prefix (e.g. `esp32/track_01`).
  - **`+ Add Virtual Device`**: Located directly beside `+ Add ESP32 Device...` above the list; creates a virtual ESP32 controller immediately for offline testing alongside **IO Simulator** and **Track Designer**.
- **`Device Details`** (bottom inspector panel for the selected controller):
  - Edit **`Custom Name`** inline and click **`Rename`**, view **`Device ID`**, **`Topic Prefix`**, and **`Type`** (`Virtual ESP32` / `MQTT Bridge`), toggle **`Status` (`Enabled`)** to immediately publish or clear its retained `IoDeviceManifest`, or click **`Remove Device`** to delete it from `~/.moduslot/data/esp32_relay.db`.

## Advertised Endpoints

Each enabled ESP32 controller advertises:

- **Inputs**: `sf_lane_1`, `sf_lane_2`, `sector_1`, `sector_2`, `pit_entry`, `pit_exit`, `marshal_pause` (`Marshal Pause / Resume`).
- **Outputs**: `start_gantry` (5-LED start lights), `sector_flag` (sector flag LED), `track_power` (track power relay).
