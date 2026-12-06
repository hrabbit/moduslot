# ModuSlot Parts Manager Catalog Manual (v1.0.0)

**Document Version**: `1.0.0`  
**Target Specification**: Universal Slot Car Track Part Specification v2.5 (5-Tier Compositional Hierarchy & 4-Layer Part Architecture)  
**User Overlay Directory**: `~/.moduslot/catalog/`

ModuSlot's **Parts Manager** (`parts_manager`) is a zero-knowledge, schema-driven catalog engine. The Python runtime contains no hardcoded brands, scales, track systems, or part dimensions—every manufacturer, tooling standard, track piece, assembly, and boxed set is defined declaratively in JSON and validated against JSON Schema Draft 2020-12.

---

## 1. Two-Tier Catalog Ingestion & User Overlay

At startup (and on **Reload Catalog** / `Ctrl+R`), `PartsManagerEngine` scans two catalog roots in order:

1. **Bundled Catalog**: `modules/parts_manager/catalog/` (tagged `origin: "bundled"`).
2. **User Catalog Overlay**: `~/.moduslot/catalog/` (tagged `origin: "user"`).

On initialization, `PartsManagerEngine` automatically creates the five tier subdirectories under `~/.moduslot/catalog/`:

```text
~/.moduslot/catalog/
├── brands/       # Tier 1: Corporate manufacturers (e.g., policar.json)
├── systems/      # Tier 2: Tooling & electrical standards (e.g., policar_132.json)
├── parts/        # Tier 3: Atomic track parts (e.g., custom 3D-printed straights/curves)
├── assemblies/   # Tier 4: Compound multi-piece assemblies
└── sets/         # Tier 5: Commercial boxed sets & BOM manifests
```

### Override & Cross-Reference Rules
* **Seamless Upward Linking**: A user-defined Tier 3 part in `~/.moduslot/catalog/parts/` can reference any bundled `system_id` (such as `"carrera_standard_124_132"` or `"scalextric_sport_132"`) to inherit its roadbed width, lane spacing, and electrical baseline.
* **Clean Override by ID**: Defining a JSON file in `~/.moduslot/catalog/` with the same primary ID (`brand_id`, `system_id`, `part_number`, or `set_id`) as a bundled entity overrides the bundled definition without modifying application files.
* **Missing Foreign Keys**: Parts referencing an unknown `system_id` (or systems referencing an unknown `brand_id`) are logged to `EventBus` / `moduslot.log` without crashing the catalog loader.

---

## 2. Five-Tier Compositional Hierarchy

ModuSlot normalizes all catalog entities into five strictly ordered tiers with upward foreign-key references:

| Tier | Entity | Directory | Primary Key | Links Upward Via |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1** | **Brand** (`Brand`) | `brands/` | `brand_id` | — (Root corporate identity) |
| **Tier 2** | **Track System** (`TrackSystem`) | `systems/` | `system_id` | `brand_id` → Tier 1 |
| **Tier 3** | **Atomic Track Part** (`TrackPart`) | `parts/` | `part_number` | `system_id` → Tier 2 |
| **Tier 4** | **Compound Assembly** (`Assembly`) | `assemblies/` | `part_number` | `system_id` → Tier 2 (`is_assembly: true`) |
| **Tier 5** | **Commercial Boxed Set** (`TrackSet`) | `sets/` | `set_id` | `brand_id` → Tier 1, `system_id` → Tier 2 |

> **Brand vs. System Rule**: Sub-lines such as **Carrera GO!!!** are **Tier 2 Track Systems** (`"system_id": "carrera_go"`, `"brand_id": "carrera"`), never standalone Tier 1 Brands.

---

## 3. Tier Schemas & Reference Examples

### 3.1 Tier 1: Brand (`brands/*.json`)

Defines corporate manufacturer identity and UI presentation tokens.

```json
{
  "schema_version": "2026-11-r1-draft.wip.1",
  "brand_id": "carrera",
  "name": "Carrera",
  "company_name": "Carrera Toys GmbH",
  "headquarters": "Puch bei Hallein, Austria",
  "website": "https://www.carrera-toys.com",
  "ui_presentation": {
    "brand_color_primary": "#E2001A",
    "brand_color_secondary": "#FFFFFF"
  }
}
```

### 3.2 Tier 2: Track System (`systems/*.json`)

Defines physical tooling defaults and electrical simulation baselines inherited by child parts.

```json
{
  "schema_version": "2026-11-r1-draft.wip.1",
  "system_id": "carrera_standard_124_132",
  "brand_id": "carrera",
  "name": "Carrera Digital 124/132 Standard Track",
  "scales": ["1:24", "1:32"],
  "system_types": ["analogue", "digital"],
  "geometry_defaults": {
    "track_width_mm": 198.0,
    "lane_spacing_mm": 99.0,
    "track_thickness_mm": 8.0,
    "slot_profile": {
      "slot_width_mm": 3.0,
      "slot_depth_mm": 8.0
    },
    "conductor_rails": {
      "rail_width_mm": 2.5,
      "rail_inset_from_slot_edge_mm": 4.5,
      "material": "stainless_steel"
    }
  },
  "electrical_baseline": {
    "nominal_supply_voltage_v": { "1:24": 18.0, "1:32": 14.8 },
    "max_recommended_current_a": 3.5,
    "linear_rail_resistance_ohms_per_m": 0.12,
    "joint_contact_resistance_ohms": 0.015,
    "max_permissible_voltage_drop_v": 2.5
  }
}
```

### 3.3 Tier 3: Atomic Track Part (`parts/*.json`) — 4-Layer Architecture

Every atomic track part links to a `TrackSystem` via `system_id` and separates physical geometry into four decoupled layers:

1. **Layer 1 (`surface`)**: Outer roadbed footprint (parametric straight/arc or polygon/mesh contour) used for 2D/3D rendering and Spaces boundary collision checks. If `track_width_mm` is omitted, it is inherited from `TrackSystem.geometry_defaults`.
2. **Layer 2 (`ports`)**: Discrete mechanical connection ports (`port_entry`, `port_exit`, branch ports) and per-lane `terminals` (`T_L0`, `T_L1`) with `(x, y, heading_deg)` used for magnetic pin snapping and 1-lane offset staggering.
3. **Layer 3 (`slots`)**: Directed guide-slot centerlines (`from_terminal` → `to_terminal`, parametric line/arc/cubic Bézier) used by the Track Designer circuit solver to compute lane lengths and loop closure.
4. **Layer 4 (`electrical`, optional)**: Powerbase or power-feed characteristics (`is_power_feed`, `feed_type`, `supply_voltage_v`, `max_current_a`, `internal_resistance_ohms`, `telemetry_support`).

```json
{
  "schema_version": "2026-11-r1-draft.wip.1",
  "part_number": "CUSTOM_STR_175",
  "system_id": "carrera_standard_124_132",
  "name": "Custom Half Straight 175mm",
  "category": "straight",
  "description": "3D-printed 175mm half-straight compatible with Carrera 1:24/1:32.",
  "surface": {
    "shape": "rectangle",
    "length_mm": 175.0
  },
  "ports": [
    {
      "port_id": "port_entry",
      "position": [0.0, 0.0],
      "heading_deg": 180.0,
      "terminals": [
        { "terminal_id": "T_L0", "lane": 0, "offset_y_mm": -49.5 },
        { "terminal_id": "T_L1", "lane": 1, "offset_y_mm": 49.5 }
      ]
    },
    {
      "port_id": "port_exit",
      "position": [175.0, 0.0],
      "heading_deg": 0.0,
      "terminals": [
        { "terminal_id": "T_L0", "lane": 0, "offset_y_mm": -49.5 },
        { "terminal_id": "T_L1", "lane": 1, "offset_y_mm": 49.5 }
      ]
    }
  ],
  "slots": [
    {
      "slot_id": "S_L0",
      "lane": 0,
      "from_port": "port_entry",
      "from_terminal": "T_L0",
      "to_port": "port_exit",
      "to_terminal": "T_L0",
      "geometry": { "type": "line", "length_mm": 175.0 }
    },
    {
      "slot_id": "S_L1",
      "lane": 1,
      "from_port": "port_entry",
      "from_terminal": "T_L1",
      "to_port": "port_exit",
      "to_terminal": "T_L1",
      "geometry": { "type": "line", "length_mm": 175.0 }
    }
  ]
}
```

### 3.4 Tier 4: Compound Assembly (`assemblies/*.json`)

Compound units (such as curved lane changers or chicane pairs) set `"is_assembly": true` and include an `assembly_info` block specifying `component_parts` and `joint_offsets_y` alongside unified outer ports and slot paths.

### 3.5 Tier 5: Commercial Boxed Set (`sets/*.json`)

Retail boxed sets set `"entity_type": "set"` and declare `brand_id`, `system_id`, optional `packaging` dimensions, and an `inventory` Bill of Materials (`part_number`, `quantity`) plus optional non-track accessories.

---

## 4. Cascading Inheritance & Legacy Compatibility

When `PartsManagerEngine` resolves a `TrackPart`:

1. If `scales` or `system_types` are omitted on the part, they are inherited from `TrackSystem.scales` and `TrackSystem.system_types`.
2. If `surface.track_width_mm` or `electrical_baseline` fields are omitted, they inherit from `TrackSystem.geometry_defaults` and `TrackSystem.electrical_baseline`.
3. **Legacy Fallbacks**: Older manifests without `system_id` map automatically via `(brand, scale)` (e.g., `"Carrera GO!!!"` → `brand_id: "carrera"`, `system_id: "carrera_go"`), and scalar `"scale"` / `"system_type"` strings normalize into arrays.

---

## 5. User Workflow & Reloading

* Open **`File -> Open User Catalog Folder`** (or navigate to `~/.moduslot/catalog/`) to drop in custom JSON files.
* Press **`Ctrl+R`** (**`Reload Catalog`**) to re-scan both bundled and user catalogs live without restarting ModuSlot. User-defined items appear in the Parts Manager tree with a **`User-Defined`** badge.
