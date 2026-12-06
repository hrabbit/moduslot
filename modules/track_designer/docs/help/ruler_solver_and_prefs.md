# Ruler Tool, Circuit Solver, Dock & Preferences

## CAD Ruler / Measurement Tool (`M`)

- Press **`M`** or click **Measure** on the toolbar to activate the Ruler Tool.
- Measure using either **two clicks** or **click-and-drag**.
- Automatically snaps to track ports/terminals, piece corners/centerlines, Space underlay vertices/walls, and grid intersections.
- Hold **`Shift`** to constrain measurements to **45° / 90°** angle increments.
- Live distance and angle readouts appear in the midpoint CAD badge pill and the persistent status bar; press **`Esc`** or right-click to cancel.

## Circuit Health Solver & Power Overlay

- **Single Powerbase Rule**: Place a Powerbase piece to root the directed multigraph reachability solver.
- **Reachability & Inert Slots**: Traces every reachable guide slot from the Powerbase exit terminals while filtering inert offset ports, and reports exact or slop-bridged loop closure.
- **Gap Locator**: Open gaps display pulsating amber/red beacons with dimension badges; click **Locate Gap** in the Properties dock to pan directly to the gap.
- **Power Overlay**: Toggle **Power Overlay** on the toolbar to render the Layer 3 rail voltage-drop heatmap and **Booster Tap Recommended** pins.

## Properties Dock, File Menu & Preferences

- **Global Telemetry & BOM** (no selection): Displays total circuit length, lane lengths, closure health, electrical voltage drop, and Bill of Materials.
- **Selected Piece Inspector**: Displays part metadata, rotation angle ghost preview with **Apply**, and **`Show in Part Manager`** to jump directly to the part's 4-layer blueprint in Parts Manager.
- **File Menu**: **New**, **Open**, **Save** (`Ctrl+S`), **Save As...** (`Ctrl+Shift+S`), **Open Recent** (`&1.`–`&8.` + **Clear Recent Tracks**), and **Open Tracks Folder** (`~/.moduslot/documents/tracks/`).
- **Preferences (`Preferences → Track Designer`)**:
  - `tolerance_mode`: **Dynamic** (`2.0 mm/piece`, `4.0 mm` floor, configurable ceiling) or **Fixed** gap tolerance.
  - `slop_per_piece_mm`, `max_gap_ceiling_mm`, and `angular_deflection_deg` (default `5.0°`).
