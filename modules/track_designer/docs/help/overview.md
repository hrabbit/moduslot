# Track Designer Workflow

The **Track Designer** module is a precision 2D CAD workspace for assembling slot car circuits with magnetic port snapping, real-time circuit health analysis, and electrical voltage-drop simulation.

## Track Head & Piece Placement

- Click any part in the **Parts Palette** to append it directly to the active **Track Head** port, or drag and drop parts directly onto the canvas for 25 mm magnetic port snapping.
- Press **`F`** to flip a curve's handedness (left/right) and **`H`** to mirror/flip horizontally before or after placement.
- Use **`R`** or the interactive rotation handle (15° snap, hold `Shift` for free rotation) to orient islands.

## Layering & Space Underlays

- Select a saved `.msspace` room file from the toolbar's **Space Underlay** dropdown to render your table boundary behind the track (`Z = -1000`) with live overhang collision highlighting.
- Use the **CAD Ruler** (`M`) to measure distances between ports, piece corners, and room walls.

## Powerbase, Loop Closure & Power Overlay

- Place a **Powerbase** piece to root the directed circuit reachability solver and verify full loop closure (with configurable Dynamic or Fixed closure tolerances in **Preferences → Track Designer**).
- Toggle **Power Overlay** on the toolbar to visualize rail voltage drop and recommended booster tap locations.
