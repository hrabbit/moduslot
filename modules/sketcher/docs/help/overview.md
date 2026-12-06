# Sketcher Space-First Drafting & Turn Radii

The **Sketcher** module lets you draw freehand track centerlines inside a room boundary and automatically synthesize closed, physically valid slot car track layouts using real catalog pieces.

## Space-First Gate & Canvas Setup

- Before drafting, select a **Space Diagram** (`.msspace`) and target **Brand / Track System** (e.g., Scalextric Sport, Carrera 124/132, Tomy AFX HO) so Sketcher knows your table limits and minimum catalog turn radii.
- The room boundary renders in Slate Gray (`#475569`) around the `(0, 0)` origin crosshair.

## Drafting Toolbar & Shortcuts

| Control | Shortcut | Description |
| --- | --- | --- |
| **`[ Pen (P) ]`** | `P` | Draw freehand vector strokes (Electric Coral `#FF5722`) smoothed with RDP and Catmull-Rom interpolation. |
| **`[ Eraser (E) ]`** | `E` | Trim strokes with a 15 mm eraser radius and re-anchor open endpoints. |
| **`[ Grid ]`** | — | Toggle the background reference grid. |
| **`[ Check Turn Radii ]`** | — | Advisory curvature check querying Parts Manager for the active Track System; highlights turns tighter than the tightest catalog curve in Bright Red (`#EF4444`) with tooltips. |
| **`[ Clear Lines ]`** | — | Remove all freehand sketch strokes. |
| **`[ Clear Track ]`** | — | Clear the generated track overlay while keeping your freehand sketch intact. |

## Magnetic Loop Closure

When dragging a stroke back within **30 mm** of the starting point $P_0$, a **green magnetic snap halo (`#22C55E`)** appears. Releasing snaps the sketch into a closed circuit ready for track generation.

See also: [Properties, Profiles, Solver Parameters & Files](moduslot-help://sketcher.dock_profiles_and_files).
