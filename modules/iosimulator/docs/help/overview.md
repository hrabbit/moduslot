# IO Simulator Overview & Message service (MQTT) Topics

The **IO Simulator** (`iosimulator`) is a headless utility module (`has_view: false`, `service_dependencies: ["mqtt"]`) that simulates a track controller over the Message service (MQTT)—letting you test **Track Designer** I/O markers, sector sensors, start lights, flags, and track power relays without physical hardware.

## Opening the Pop-Out Simulator Window

Open the floating modeless **IO Simulator** window side-by-side with Track Designer from either location (when the `iosimulator` module is enabled in **Preferences → Installed Modules**):

- Click the **`IO Simulator`** button in the persistent bottom Status Bar.
- Select **Tools → Open IO Simulator...**.

## Simulated Inputs & Outputs

- **Connection Header**: Displays live Message service connection status (`Message service: Connected` / `Message service: Offline`), `device_id` (`esp32_sim_01`), and **`Re-announce Discovery`** to republish the retained manifest.
- **Sensor Triggers (Inputs → Message service (MQTT))**:
  - Buttons for **Start/Finish L1** (`sf_lane_1`), **Start/Finish L2** (`sf_lane_2`), **Sector 1** (`sector_1_all`), **Sector 2** (`sector_2_all`), **Pit Entry** (`pit_entry`), and **Pit Exit** (`pit_exit`).
  - **`▶ Auto-Lap Sequence`**: Fires `Start/Finish L1 → Sector 1 → Sector 2 → Start/Finish L1` on a configurable `QTimer` interval for hands-free pulse testing.
- **Circuit Lights & Relays (Outputs ← Message service (MQTT))**:
  - **5-LED Start Gantry** (`start_gantry`): `off`, `red_1`–`red_5`, `green`, `yellow`.
  - **Sector Flag LED** (`sector_flag`): `off`, `green`, `yellow`, `red`, `blue`.
  - **Track Power Relay** (`track_power`): `ON` / `OFF`.
- **Live Message service (MQTT) Traffic Log**: Monospace log displaying every published event and received command with a **`Clear`** button.

## External Registered Devices (Input Simulator)

The **External Registered Devices (Input Simulator)** panel automatically subscribes to `IoDiscoveryRegistry` and dynamically generates trigger buttons for every online external device (`module_id != "iosimulator"`, such as **Scalextric ARC PRO** or third-party hardware plugins). Clicking any generated button publishes a simulated input event to `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>` and logs `[SIM ->] ...` in the Live Message service (MQTT) Traffic Log so you can test Track Designer markers without physical hardware.

## MQTT Topic Contract

- **Discovery (retained)**: `moduslot/io/discovery/iosimulator/esp32_sim_01`
- **Input Events**: `moduslot/io/event/iosimulator/esp32_sim_01/<endpoint_id>`
- **Output Commands**: `moduslot/io/command/iosimulator/esp32_sim_01/<endpoint_id>`
