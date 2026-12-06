# I/O Markers, Endpoint Binding & Live Testing

Track Designer supports logical **I/O Markers** anchored directly to placed track pieces (`instance_id`, `lane`, `offset_mm`) and bound dynamically to hardware or simulated devices discovered over MQTT.

## Placing & Editing I/O Markers

- Click **`Add I/O Marker`** on the top toolbar, then click any placed track piece to attach a marker.
- Markers inherit their parent track piece's position, rotation, and flip transform automatically. Deleting a track piece also removes its attached markers (fully reversible via `Ctrl+Z` / `Ctrl+Y`).
- Supported roles:
  - **Inputs**: `lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `speed_trap`
  - **Outputs**: `start_lights`, `flag_indicator`, `power_relay`

## Properties Dock Inspector & Endpoint Binding

Click any I/O marker on the canvas to open the **I/O Marker Inspector** in the right Properties Dock:

- Edit **Label**, **Role**, **Lane** (`All`, `L0`, `L1`), and **Offset (mm)**.
- **Bound Endpoint**: Lists all online matching-direction MQTT endpoints discovered by `IoDiscoveryRegistry` plus `(Unbound / Virtual)`.
- **Live Pulse Feedback**: Whenever a bound input sensor publishes an MQTT event on `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>`, its canvas marker flashes a bright green highlight ring for ~600 ms.
- **Testing Outputs (`⚡ Test Output`)**: For output markers (`start_lights`, `flag_indicator`, `power_relay`), select a command from the bound endpoint's supported commands (e.g., `red_1`–`red_5`, `green`, `yellow`, `on`, `off`) and click **`⚡ Test Output`** to publish an MQTT command immediately.
- Click **`🗑 Delete Marker`** to remove the marker (undoable via `QUndoStack`).

When no piece or marker is selected, the Global Telemetry pane displays a compact **Configured I/O & Sectors** summary whenever I/O markers are present.
