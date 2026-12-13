# Ruler Tool, Circuit Solver, Dock & Preferences

## CAD Ruler / Measurement Tool (`M`)

- Press **`M`** or click **Measure** on the toolbar to activate the Ruler Tool.
- Measure using either **two clicks** or **click-and-drag**.
- Automatically snaps to track ports/terminals, piece corners/centerlines, Space underlay vertices/walls, and grid intersections.
- Hold **`Shift`** to constrain measurements to **45° / 90°** angle increments.
- Live distance and angle readouts appear in the midpoint CAD badge pill and the persistent status bar; press **`Esc`** or right-click to cancel.

## Circuit Health Solver, Flow Direction & Power Overlay

- **Single Powerbase Rule**: Place a Powerbase piece to root the directed multigraph reachability solver.
- **Track Flow Direction & Start Grid / Powerbase Arrows**:
  - Every start-grid (`is_start_grid: true`) and powerbase (`is_powerbase: true` / `is_power_feed: true`) piece renders a large, high-contrast directional arrow on the canvas pointing in the circuit's active travel direction.
  - When the layout uses only bidirectional parts, flow direction defaults to the primary start-grid / powerbase orientation (`"forward"`) and can be reversed at any time using **`Swap Flow Direction`** in the **Properties** tab of any start-grid or powerbase piece (updating all start-grid/powerbase arrows synchronously, supporting Undo/Redo, and persisting to `metadata.flow_direction`).
  - When one or more **directional parts** (such as digital lane changers or pit divergers/merges) are placed and agree on a travel direction, the layout's flow direction automatically updates to match them and locks **`Swap Flow Direction`** until all directional parts are removed.
  - **Directional Conflict Detection**: If two or more directional parts contradict each other's travel direction, all conflicting pieces are highlighted in red on the canvas with an error tooltip, **`Swap Flow Direction`** stays locked, and the **Circuit Health** card displays an error banner with **`Inspect Conflict`** to select the contradicting pieces so you can flip, rotate, or remove them.
- **Track Mode (`Analog` / `Digital`)**:
  - New layouts default to **Analog** (`metadata.track_mode = "analog"`). You can switch between **Analog** and **Digital** in the **Track Mode** card of the Properties dock (or directly inside a selected Powerbase's **Properties** tab) with full Undo/Redo support.
  - Dual-mode powerbases such as the Scalextric ARC PRO (`C8435`) support both Analog and Digital operation, so placing `C8435` with standard straights and curves keeps **Track Mode** unlocked and switchable.
  - Placing any **digital-only** part (e.g., digital lane changers or pit divergers) automatically switches the layout to **Digital** and locks the selector until all digital-only parts are removed. Similarly, **analog-only** parts (e.g., `C8222`) lock the layout to **Analog**.
  - **Analog/Digital Conflict Detection**: Mixing analog-only and digital-only parts on the same layout highlights the incompatible pieces in red on the canvas with an error tooltip, locks the mode selector, and displays an **Analog/Digital conflict** banner with **`Inspect Mode Conflict`** in Circuit Health.
- **Reachability & Inert Slots**: Traces every reachable guide slot from the Powerbase exit terminals in the active flow direction while filtering inert offset ports, and reports exact or slop-bridged loop closure.
- **Gap Locator**: Open gaps display pulsating amber/red beacons with dimension badges; click **Locate Gap** in the Properties dock to pan directly to the gap.
- **Power Overlay**: Toggle **Power Overlay** on the toolbar to render the Layer 3 rail voltage-drop heatmap and **Booster Tap Recommended** pins.

## Properties Dock, File Menu & Preferences

- **Global Telemetry & BOM** (no selection): Displays total circuit length, lane lengths, closure health, electrical voltage drop, and Bill of Materials.
- **Selected Piece Inspector**: Displays part metadata, rotation angle ghost preview with **Apply**, and **`Show in Part Manager`** to jump directly to the part's 4-layer blueprint in Parts Manager.
- **File Menu**: **New**, **Open**, **Save** (`Ctrl+S`), **Save As...** (`Ctrl+Shift+S`), **Open Recent** (`&1.`–`&8.` + **Clear Recent Tracks**), and **Open Tracks Folder** (`~/.moduslot/documents/tracks/`).
- **Preferences (`Preferences → Track Designer`)**:
  - `tolerance_mode`: **Dynamic** (`2.0 mm/piece`, `4.0 mm` floor, configurable ceiling) or **Fixed** gap tolerance.
  - `slop_per_piece_mm`, `max_gap_ceiling_mm`, and `angular_deflection_deg` (default `5.0°`).
  - **Dashboard Widget → Show widget on Dashboard**: Toggle whether the Track Designer summary card is displayed on the home Dashboard (updates live on save).
