# I/O Markers, Endpoint Binding & Live Testing

Track Designer supports logical **I/O Markers** anchored directly to placed track pieces (`instance_id`, dynamic Layer 3 `slot`, `offset_mm`) and bound dynamically to hardware or virtual devices discovered over the **Message service (MQTT)**.

## Placing & Managing Multiple Sensors Per Track Piece

- **From the Part Properties Panel**: Click any single placed track piece to view the **`I/O & SENSORS ON THIS PIECE`** section in the right Properties Dock:
  - Choose a role preset and click **`+ Add Sensor / I/O`** to attach one or **multiple** sensors/actuators to that piece.
  - Every attached marker appears in the piece's list with quick **`Edit`** and **`🗑`** buttons.
  - When multiple markers share the same piece and offset, the canvas automatically staggers their badges perpendicularly so each marker remains visible and clickable.
- **From the Toolbar**: Click **`Add I/O Marker`** on the top toolbar, then click any placed track piece to attach a marker.
- Markers inherit their parent track piece's position, rotation, and flip transform automatically. Deleting a track piece also removes its attached markers (fully reversible via `Ctrl+Z` / `Ctrl+Y`).
- Supported roles:
  - **Inputs**: `lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `speed_trap`
  - **Outputs**: `start_lights`, `flag_indicator`, `power_relay`

## Properties Dock Inspector & Dynamic Slot Selection

Click any I/O marker on the canvas (or click **`Edit`** in the parent piece's sensor list) to open the **I/O Marker Inspector**:

- Click **`← Back to Piece`** to jump straight back to the parent track piece's Properties view.
- **Slot / Lane**: Dynamically populated from the parent part's actual Layer 3 slots (1-slot pit piece, 2-slot standard piece, 4-slot/crossover piece, plus **`All`**).
- **Offset (mm)**: Clamped dynamically to the selected slot's `length_mm`.
- **Message service (MQTT) Endpoint**: Lists all online matching-direction endpoints discovered by `IoDiscoveryRegistry` plus `(Unbound / Virtual)`. Bound markers automatically sync to `IoDiscoveryRegistry` so **IO Simulator** shows live track-part mappings.
- **Live Pulse Feedback**: Whenever a bound input sensor publishes an event on `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>`, its canvas marker flashes a bright green highlight ring for ~600 ms.
- **Testing Outputs (`⚡ Test Output`)**: For output markers (`start_lights`, `flag_indicator`, `power_relay`), select a command and click **`⚡ Test Output`** to publish a Message service command immediately.
- Click **`🗑 Delete Marker`** to remove the marker (undoable via `QUndoStack`).
