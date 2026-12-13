# ModuSlot Track Designer File Specification (v1.2.0)

**Document Version**: `1.2.0`  
**Module ID**: `track_designer` (`TrackDesignerModule`)  
**Storage Directory**: `~/.moduslot/documents/tracks/<name>.json`

The **Track Designer** (`track_designer`) persists interactive circuit layouts as self-describing JSON documents under `~/.moduslot/documents/tracks/`. Each layout records placed catalog part instances, Layer 2 port-to-port topological connections, optional Space underlay references, and an itemized Bill of Materials (BOM).

---

## 1. Document Storage & Lifecycle

* **File Location**: `~/.moduslot/documents/tracks/*.json` (automatically created if missing).
* **File Extensions**: `.json` (or `.track.json`).
* **Dirty State & Safe Shutdown**: `TrackDesignerModule.is_dirty()` tracks `not undo_stack.isClean()`. On application close or module deactivation, `prompt_save_dialog()` offers **Save**, **Discard**, and **Cancel**; canceling either the prompt or the `Save As` dialog aborts shutdown/deactivation cleanly.
* **Dashboard & Recent Files**: Saving a layout updates `ConfigManager`'s recent tracks list (`File -> Open Recent`) and refreshes the Track Designer summary card on the home Dashboard.

---

## 2. JSON File Format (`~/.moduslot/documents/tracks/*.json`)

```json
{
  "schema_version": "2026-11-r1-draft.wip.1",
  "entity_type": "track_layout",
  "metadata": {
    "name": "Basement GP",
    "created_at": "2026-12-05T18:30:00Z",
    "modified_at": "2026-12-05T18:45:00Z",
    "units": "mm",
    "description": "Custom digital slot car layout",
    "active_space_file": "/home/user/.moduslot/documents/spaces/Basement_Slot_Room.json",
    "track_mode": "digital",
    "flow_direction": "forward"
  },
  "placed_pieces": [
    {
      "instance_id": "PB_1",
      "part_number": "C8435",
      "system_id": "scalextric_sport_132",
      "position": [0.0, 0.0],
      "elevation_z": 0,
      "rotation_deg": 0.0,
      "flipped": false
    },
    {
      "instance_id": "STR_1",
      "part_number": "C8205",
      "system_id": "scalextric_sport_132",
      "position": [0.0, 350.0],
      "elevation_z": 0,
      "rotation_deg": 0.0,
      "flipped": false
    }
  ],
  "connections": [
    {
      "from_instance": "PB_1",
      "from_port": "port_exit",
      "to_instance": "STR_1",
      "to_port": "port_entry",
      "mated_terminals": [
        { "from": "T_L0", "to": "T_L0" },
        { "from": "T_L1", "to": "T_L1" }
      ]
    }
  ],
  "bill_of_materials": [
    { "part_number": "C8435", "name": "ARC PRO Digital Powerbase Straight", "quantity": 1 },
    { "part_number": "C8205", "name": "Standard Straight 350mm", "quantity": 1 }
  ],
  "io_nodes": [
    {
      "node_id": "io_1",
      "label": "Sector 1 Gate",
      "direction": "input",
      "role": "sector_gate",
      "instance_id": "STR_1",
      "lane": "all",
      "offset_mm": 175.0,
      "bound_endpoint": "esp32_relay/esp32_01/sector_1"
    }
  ]
}
```

---

## 3. Field & Section Reference

### 3.1 Top-Level & `metadata`

| Field | Type | Required | Description |
| :--- | :--- | :--- | :--- |
| `schema_version` | `string` | Yes | Track layout schema version (`"2026-11-r1-draft.wip.1"`). |
| `entity_type` | `string` | Yes | Must be `"track_layout"`. |
| `metadata.name` | `string` | Yes | Layout display name. |
| `metadata.created_at` | `string` | Yes | ISO-8601 UTC creation timestamp. |
| `metadata.modified_at` | `string` | Yes | ISO-8601 UTC last-modified timestamp. |
| `metadata.units` | `string` | No | Coordinate units (`"mm"`). |
| `metadata.description` | `string` | No | Optional user notes. |
| `metadata.active_space_file` | `string \| null` | No | Path to a Space document (`~/.moduslot/documents/spaces/*.json`) for boundary collision overlays. |
| `metadata.track_mode` | `"analog" \| "digital"` | No | Operating mode of the track (`"analog"` or `"digital"`). Defaults to `"analog"` if omitted in legacy files; automatically locked to `"digital"` when digital-only parts are placed, or user-toggleable when only dual-mode parts (such as `C8435`) are present. |
| `metadata.flow_direction` | `"forward" \| "reverse"` | No | Travel direction relative to the primary start-grid / powerbase anchor (`"forward"` = `port_entry -> port_exit`, `"reverse"` = `port_exit -> port_entry`). Defaults to `"forward"` if omitted; automatically locked when directional parts are present. |

### 3.2 `placed_pieces`

Each entry represents a single `PlacedTrackItem` on the `TrackCanvas`:

| Field | Type | Description |
| :--- | :--- | :--- |
| `instance_id` | `string` | Unique identifier for this placed instance within the layout (e.g., `"PB_1"`). |
| `part_number` | `string` | Catalog SKU resolved dynamically from `parts_manager` at load time. |
| `system_id` | `string` | Tier 2 TrackSystem ID (`"scalextric_sport_132"`, `"carrera_standard_124_132"`, etc.). |
| `position` | `[float, float]` | World `(x, y)` coordinates in mm. |
| `elevation_z` | `int` | Compacted Z-index layer (`0`, `1`, `2`, ...) for bridges and overpasses. |
| `rotation_deg` | `float` | Orientation angle in degrees. |
| `flipped` | `bool` | Whether the piece is mirrored/flipped (`F` key) relative to its canonical orientation. |

### 3.3 `connections`

Explicit Layer 2 port-to-port and terminal-to-terminal topological joints:

* **`from_instance` / `from_port`** and **`to_instance` / `to_port`**: Identifies the two mated `PlacedTrackItem` ports.
* **`mated_terminals`**: Array of `{ "from": "<terminal_id>", "to": "<terminal_id>" }` pairs. Supports standard dual-to-dual mates (`T_L0↔T_L0`, `T_L1↔T_L1`), single-to-dual pit/squeeze mates, and 1-lane offset staggered mates (`T_L0↔T_L1`).

### 3.4 `bill_of_materials`

Summarizes total part counts (`part_number`, `name`, `quantity`) for quick inspection without loading the full canvas.

### 3.5 `io_nodes` (Optional)

Array of logical sensor and actuator bindings anchored to placed track pieces (defaults to `[]` if omitted). Downstream modules (such as race control) read `io_nodes` to discover what track sensors and outputs are configured and which live MQTT endpoints they map to:

| Field | Type | Description |
| :--- | :--- | :--- |
| `node_id` | `string` | Unique identifier for the I/O marker within the layout (e.g., `"io_1"`). |
| `label` | `string` | User-assigned display label (e.g., `"Sector 1 Gate"`). |
| `direction` | `"input" \| "output"` | Whether the node is a track sensor (`"input"`) or actuator (`"output"`). |
| `role` | `string` | Logical role (`lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `speed_trap`, `marshal_pause` for inputs; `start_lights`, `flag_indicator`, `power_relay`, `race_control`, `car_control`, `position_tower` for outputs). |
| `scope` | `"piece" \| "global"` | Optional scope discriminator. Set to `"global"` for track-wide I/O nodes not anchored to a placed piece; omitted or `"piece"` for piece-anchored markers. |
| `instance_id` | `string \| null` | `instance_id` of the parent `PlacedTrackItem` in `placed_pieces`, or `null` for track-wide global I/O nodes (`start_lights`, `flag_indicator`, `power_relay`, `marshal_pause`, etc.). |
| `lane` | `string \| null` | Target Layer 3 slot identifier on the parent piece (`"0"`, `"1"`, or `"all"`), or `null` for global nodes. |
| `offset_mm` | `float \| null` | Distance in `mm` along the selected slot from its entry port, or `null` for global nodes. |
| `bound_endpoint` | `string \| null` | Bound `IoDiscoveryRegistry` endpoint key (`"<module_id>/<device_id>/<endpoint_id>"`), or `null` / empty when unbound. |

* **Input event payloads** (`moduslot/io/event/<key>`):
  * Lane-based hardware emits `{"lane": <int>, "timestamp_ms": <int>}`.
  * Digital address-based hardware emits `{"address": <0..7>, "sector": <int>, "timestamp_ms": <int>}` (where `6` = autonomous car, `7` = pace car).
* **Standardized output `kind`s**: `"lights"`, `"relay"`, `"race_control"` (`{"command": "start"|"pause"|"reset"}`), `"car_control"` (`{"command": "set_speed"|"set_brake"|"set_fuel"|"set_power_limit", "address"|"lane": <int>, "value": <int>}`), and `"display"` (`{"command": "set_pos"|"set_lap"|"clear", ...}`).

---

## 4. Deserialization & Solver Reconstruction

When `TrackSerializer.deserialize_layout()` loads a `.json` track file:

1. Clears the active `TrackCanvas`, `QUndoStack`, and circuit graph.
2. Resolves each `part_number` against `parts_manager` to reconstruct Layer 1–4 geometries at the recorded `position`, `rotation_deg`, `flipped`, and `elevation_z`.
3. Re-establishes `connections` across Layer 2 terminals.
4. Reloads `metadata.active_space_file` (if present on disk) and runs Layer 1 boundary containment checks.
5. Restores `metadata.track_mode` (defaulting to `"analog"`) and `metadata.flow_direction` (defaulting to `"forward"`), then runs the track mode, flow direction, and `CircuitHealthAnalyzer` solvers to lock/validate mode and directional parts, recompute lane lengths, check loop closure tolerances (default `15.0 mm` gap / `5.0°` deflection), and highlight any conflicts or dead ends.
