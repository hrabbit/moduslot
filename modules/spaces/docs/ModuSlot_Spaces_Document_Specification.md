# ModuSlot Spaces Document Specification (v1.0.0)

**Document Version**: `1.0.0`  
**Module ID**: `spaces` (`SpacesModule`)  
**Storage Directory**: `~/.moduslot/documents/spaces/<name>.json`

The **Spaces** module defines physical room perimeters, table footprints, and interior cutouts/pillars as validated 2D vector polygons. Saved Space documents act as optional spatial underlays in **Track Designer** (`soft_dependencies`) so track layouts can be checked against real-world physical boundaries.

---

## 1. Document Storage & Coordinate Conventions

* **File Location**: `~/.moduslot/documents/spaces/*.json` (automatically created if missing).
* **Coordinate Units**: Millimeters (`mm`), stored in a 2D Cartesian plane.
* **Bounding-Box Center Normalization**: On save, `SpaceDocument.normalize_to_bbox_center()` computes the global axis-aligned bounding box across all loops:
  $$\text{center}_x = \frac{x_{\min} + x_{\max}}{2}, \qquad \text{center}_y = \frac{y_{\min} + y_{\max}}{2}$$
  and translates every handle by $(-\text{center}_x, -\text{center}_y)$ so the Space is centered cleanly around `(0, 0)` when loaded in Spaces or overlaid in Track Designer.

---

## 2. Geometry & Topology Rules

### 2.1 Handles & Segments
* **Handle (`Handle`)**: A 2D vertex `(id, position: Point2D)`.
* **Degree Constraint ($\le 2$)**: Every handle may connect to **at most 2 segments**—branching or T-junctions are disallowed so every connected chain forms a clean 1-manifold boundary.
* **Segment (`Segment`)**: Connects `handle_a_id` to `handle_b_id`.
  * **Straight Segment** (`is_curve: false`, `bow_offset: 0.0`).
  * **Circular Arc Segment** (`is_curve: true`, `bow_offset != 0.0`): Defined by the chord between `handle_a` and `handle_b` plus a perpendicular midpoint sagitta (`bow_offset` in mm). Radius $R$ is computed as:
    $$R = \frac{|h|}{2} + \frac{L^2}{8|h|}$$
    where $L$ is the chord length and $h$ is `bow_offset`.

### 2.2 Polygon Loops & Cutout Subtraction
* **Closed & Simple**: A `PolygonLoop` is valid only when it forms a closed circuit (`is_closed: true`) with zero self-intersections (`is_self_intersecting: false`). Unclosed or self-intersecting loops are flagged in red and excluded from valid usable area.
* **Boolean Cutouts (Holes)**: Any valid closed loop completely enclosed within an outer `PolygonLoop` (tested via ray-casting / winding number) is treated as an obstacle/pillar cutout and subtracted from the outer polygon's gross area (`calculate_net_area()`).

---

## 3. JSON File Format (`~/.moduslot/documents/spaces/*.json`)

```json
{
  "schema_version": "1.0.0",
  "entity_type": "space_document",
  "name": "Basement Slot Room 4x8",
  "metadata": {
    "created_at": "2026-12-05T18:00:00Z",
    "modified_at": "2026-12-05T18:15:00Z",
    "units": "mm",
    "notes": "Main L-shaped table with support column cutout"
  },
  "loops": [
    {
      "id": "loop_outer",
      "is_closed": true,
      "is_cutout": false,
      "handles": [
        { "id": "h1", "position": [-1200.0, -600.0] },
        { "id": "h2", "position": [1200.0, -600.0] },
        { "id": "h3", "position": [1200.0, 600.0] },
        { "id": "h4", "position": [-1200.0, 600.0] }
      ],
      "segments": [
        { "id": "s1", "handle_a_id": "h1", "handle_b_id": "h2", "is_curve": false, "bow_offset": 0.0 },
        { "id": "s2", "handle_a_id": "h2", "handle_b_id": "h3", "is_curve": false, "bow_offset": 0.0 },
        { "id": "s3", "handle_a_id": "h3", "handle_b_id": "h4", "is_curve": false, "bow_offset": 0.0 },
        { "id": "s4", "handle_a_id": "h4", "handle_b_id": "h1", "is_curve": false, "bow_offset": 0.0 }
      ]
    },
    {
      "id": "loop_pillar",
      "is_closed": true,
      "is_cutout": true,
      "handles": [
        { "id": "h5", "position": [-150.0, -150.0] },
        { "id": "h6", "position": [150.0, -150.0] },
        { "id": "h7", "position": [150.0, 150.0] },
        { "id": "h8", "position": [-150.0, 150.0] }
      ],
      "segments": [
        { "id": "s5", "handle_a_id": "h5", "handle_b_id": "h6", "is_curve": false, "bow_offset": 0.0 },
        { "id": "s6", "handle_a_id": "h6", "handle_b_id": "h7", "is_curve": false, "bow_offset": 0.0 },
        { "id": "s7", "handle_a_id": "h7", "handle_b_id": "h8", "is_curve": false, "bow_offset": 0.0 },
        { "id": "s8", "handle_a_id": "h8", "handle_b_id": "h5", "is_curve": false, "bow_offset": 0.0 }
      ]
    }
  ]
}
```

### Field Reference

| Field | Type | Description |
| :--- | :--- | :--- |
| `schema_version` | `string` | Space document schema version (`"1.0.0"`). |
| `entity_type` | `string` | Must be `"space_document"`. |
| `name` | `string` | Human-readable space title shown in Spaces, Dashboard, and Track Designer underlays. |
| `metadata` | `object` | `created_at` (ISO-8601 UTC), `modified_at` (ISO-8601 UTC), `units` (`"mm"`), and optional `notes`. |
| `loops` | `array[object]` | Ordered list of `PolygonLoop` objects. |
| `loops[].handles` | `array[object]` | Vertex list (`id`, `position: [x, y]` in mm relative to bounding-box center). |
| `loops[].segments` | `array[object]` | Edge list (`id`, `handle_a_id`, `handle_b_id`, `is_curve`, `bow_offset`). |

---

## 4. Cross-Module Sync & PDF Blueprint Export

* **Live Underlay Sync**: Saving or modifying a Space in `~/.moduslot/documents/spaces/` notifies **Track Designer** so any open layout referencing that `active_space_file` refreshes its boundary underlay and re-runs Layer 1 containment checks.
* **PDF Blueprint Export (`File -> Export as PDF...` / `Ctrl+Shift+P`)**: Generates a single-page vector technical drawing showing the normalized outer boundary, subtracted cutouts, edge length/angle/radius callouts, and a title block reporting gross, obstacle, and net usable area ($m^2$ and $\text{sq ft}$).
