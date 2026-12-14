# IO Simulator Overview & Message service (MQTT) Topics

The **IO Simulator** (`iosimulator`) is a headless utility module (`has_view: false`, `service_dependencies: ["mqtt"]`) that dynamically discovers every online hardware or virtual controller registered in `IoDiscoveryRegistry`—such as **ESP32 Relay** (`esp32_relay`), **Scalextric ARC PRO** (`scalextric_arc_pro`), or third-party bridges—letting you trigger simulated inputs and monitor live output commands without physical hardware.

## Opening the Pop-Out Simulator Window

Open the floating modeless **IO Simulator** window side-by-side with Track Designer from either location (when `iosimulator` is enabled in **Preferences → Installed Modules**):

- Click the **`IO Simulator`** button in the persistent bottom Status Bar.
- Select **Tools → Open IO Simulator...**.

## Tabbed Per-Device Interface

![IO Simulator window showing live device input triggers, output indicators, and MQTT traffic log](images/io-simulator.png)

*Figure 1: The floating IO Simulator window displaying per-device tabs, styled input triggers (including Marshal Pause / Resume), live output indicators, and the Message service (MQTT) traffic log.*

- **One Tab Per Online Device**: Each online `IoDeviceManifest` gets its own tab labeled **`[{type}] {device_name}`** (for example, `[ESP32] Virtual ESP32 1` or `[ARC PRO] Virtual ARC PRO 1`). The active tab is preserved across refreshes.
- **Sensor & Output Style Badges**:
  - **Inputs**: Styled by sensor type (`⚡ Optical`, `📡 Gate Trigger`, `🔘 Trigger`), including both lane/sector sensors and global track input triggers such as **Marshal Pause / Resume** (`marshal_pause`). Clicking any button publishes a non-retained event to `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>`.
  - **Outputs**: Live visual indicators (`🚦 Start Gantry` 5-LED strip, `🚩 Sector Flag` color pill, `🔌 Power Relay` `ON`/`OFF` badge) update in real time when `moduslot/io/command/<module_id>/<device_id>/<endpoint_id>` arrives.
- **Active Track Part Mapping**:
  - Whenever an endpoint is bound to a marker on the currently active track in **Track Designer**, **IO Simulator** displays the exact mapping (`📍 Track: "<label>" • <part_number> (<instance_id>) • <slot> @ <offset> mm`) directly beneath that endpoint's control.
  - Unmapped endpoints display `Not mapped on current track`.
- **Live Message service (MQTT) Traffic Log**: Monospace log displaying every simulated input event and received command with a **`Clear Log`** button.
