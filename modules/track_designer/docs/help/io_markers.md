# I/O Markers, Endpoint Binding & Live Testing

Track Designer supports logical **I/O Markers & Sensors** anchored directly to placed track pieces (`instance_id`, dynamic Layer 3 `slot`, `offset_mm`) and bound dynamically to hardware or virtual devices discovered over the **Message service (MQTT)**.

## Managing Multiple Sensors via the Track Properties `Sensors` Tab

Click any single placed track piece on the canvas to display the **`Properties`** and **`Sensors`** tabs in the right **Track Properties** dock:

- **`Properties` Tab**: Displays part title, **Show in Part Manager**, **Rotation**, **Layer / Elevation**, **Flip (F)**, and **Delete (Del)**.
- **`Sensors` Tab** (displays a live count badge when sensors are attached, e.g. `Sensors (2)`):
  - Choose a role preset (`lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `speed_trap`, `start_lights`, `flag_indicator`, `power_relay`, `race_control`, `car_control`, `position_tower`) and click **`+ Add Sensor`** to attach one or **multiple** sensors/actuators to the selected piece via `QUndoStack`.
  - Newly added sensors are automatically selected in the piece's sensor list so you can configure them immediately in the inline details form below.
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
