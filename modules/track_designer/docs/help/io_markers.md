# I/O Markers, Global Track Sensors, Endpoint Binding & Live Testing

Track Designer supports both **piece-anchored I/O Markers** (`instance_id`, dynamic Layer 3 `slot`, `offset_mm`) and **track-wide Global Sensors & Outputs** (`scope: "global"`, `instance_id: null`), bound dynamically to hardware or virtual devices discovered over the **Message service (MQTT)**.

## Global Track-Level `Sensors` Tab (No Piece Selected)

![Track Properties dock showing the Sensors tab with Add Sensor and inline configuration](images/track-properties-sensors.png)

*Figure 1: The Track Properties dock `Sensors` tab displaying configured track-wide I/O nodes, the left-aligned `+ Add Sensor` action, and inline endpoint binding controls.*

With no track piece selected on the canvas, the right **Track Properties** dock presents **`Properties`** and **`Sensors`** tabs:

- **`Properties` Tab**: Circuit Health, Track Mode (Analog/Digital), Lane Metrics, Footprint, Electrical Telemetry, and Bill of Materials.
- **`Sensors` Tab** (shows count when configured, e.g. `Sensors (2)`):
  - Click the left-aligned **`+ Add Sensor`** button to add a track-wide I/O node (undoable via `QUndoStack`), then choose its **`Role:`** (`start_lights`, `flag_indicator`, `power_relay`, `race_control`, `car_control`, `position_tower`, `marshal_pause`), **`Label:`**, and **`Message service (MQTT):`** endpoint in the form below.
  - Global nodes are not tied to a physical track piece (no `Slot / Lane` or `Offset (mm)` fields) and do not clutter the canvas with piece markers.

## Managing Piece Sensors via the Track Properties `Sensors` Tab

Click any single placed track piece on the canvas to display the **`Properties`** and **`Sensors`** tabs in the right **Track Properties** dock:

- **`Properties` Tab**: Displays part title, **Show in Part Manager**, **Rotation**, **Layer / Elevation**, **Flip (F)**, and **Delete (Del)**.
- **`Sensors` Tab** (displays a live count badge when sensors are attached, e.g. `Sensors (2)`):
  - Click the left-aligned **`+ Add Sensor`** button to attach a new sensor/actuator to the selected piece via `QUndoStack` (defaulting to `lap_gate`).
  - Newly added sensors are automatically selected in the piece's sensor list so you can immediately choose the desired **`Role:`**, **`Label:`**, **`Slot / Lane:`**, **`Offset (mm):`**, and **`Message service (MQTT):`** endpoint in the inline details form below.
  - Clicking an `IoMarkerItem` badge directly on the canvas selects its parent track piece, switches Track Properties to the **`Sensors`** tab, and highlights that sensor in the list.
  - When multiple markers share the same piece and offset, the canvas automatically staggers their badges perpendicularly so each marker remains visible and clickable.
  - Markers inherit their parent track piece's position, rotation, and flip transform automatically. Deleting a track piece also removes its attached markers (fully reversible via `Ctrl+Z` / `Ctrl+Y`).

## Inline Sensor Configuration & Live Testing

With a sensor selected in the **`Sensors`** tab:

- **Label & Role**: Rename the sensor or change its input/output role.
- **Slot / Lane**: Dynamically populated from the parent part's actual Layer 3 slots (1-slot pit piece, 2-slot standard piece, 4-slot/crossover piece, plus **`All`**).
- **Offset (mm)**: Clamped dynamically to the selected slot's `length_mm`.
- **Message service (MQTT)**: Lists all online matching-direction endpoints discovered by `IoDiscoveryRegistry` plus `(Unbound / Virtual)`. Bound markers automatically sync to `IoDiscoveryRegistry` so **IO Simulator** shows live track-part mappings.
- **Live Pulse Feedback**: Whenever a bound input sensor publishes an event on `moduslot/io/event/<module_id>/<device_id>/<endpoint_id>`, its canvas marker flashes a bright green highlight ring for ~600 ms.
- **Testing Outputs (`⚡ Test Output`)**: For output markers (`start_lights`, `flag_indicator`, `power_relay`, `race_control`, `car_control`, `position_tower`), select a command and click **`⚡ Test Output`** to publish a Message service command (including parameterized JSON payloads for race control, car control, and position tower displays) immediately.
- Click **`🗑 Delete Sensor`** to remove the selected sensor (undoable via `QUndoStack`).
