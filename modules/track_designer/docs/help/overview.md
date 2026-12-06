# Track Designer Toolbar, Track Head & Piece Placement

The **Track Designer** is a 2D CAD workspace for building slot car circuits with port-to-port magnetic snapping, undo/redo, Space underlay collision checks, and electrical analysis.

## Toolbar & Selectors

- **Brand & Scale / Track System Dropdowns**: Filter the floatable/dockable **Parts Palette** (`Ctrl+F` real-time search, `Esc` to clear).
- **Space Underlay Selector**: Pick a recent `.msspace` file or choose **Open Space File...** to render a room boundary behind the track (`Z = -1000`) with live overhang collision highlighting.
- **`[ Grid ]`** & **`[ Snap ]`**: Toggle background grid lines and snapping behavior.
- **`[ Select | Measure (M) ]`**: Mutually exclusive pointer selection mode and CAD Ruler tool.
- **Z-Index Layering (`[ Bring to Front | Move Up | Move Down | Send to Back ]`)**: Control overpass/underpass visual stacking order for multi-level bridges.
- **`[ Center | Zoom to Fit ]`** (`Ctrl+0`): Center the viewport on the circuit or fit all placed pieces.

## Track Head & Placement Workflow

- **Track Head Arrow**: Marks the active open port where newly clicked parts attach.
- **Click-to-Append**: Click any part in the Parts Palette to snap it directly onto the Track Head (or `(0, 0)` on an empty canvas).
- **Drag-and-Drop**: Drag parts directly from the Parts Palette onto the canvas for **25 mm magnetic port snapping** with simultaneous dual-end snap previews.
- **Orientation & Flipping**:
  - Press **`F`** to flip a curve's handedness (left/right).
  - Press **`H`** to switch the active Track Head port (or right-click any port and choose **Set as Track Head**).
  - Press **`R`** or drag the interactive Rotation Handle (15° snap, hold **`Shift`** for free rotation).
- **Selection & Multi-Lane Staggering**:
  - **Single-click**: Select one piece.
  - **Double-click**: Select the entire BFS-connected track island for group dragging or rotation.
  - **`Ctrl+Drag`**: Rubber-band box selection; **`Shift+Click`**: toggle individual pieces in the selection.
  - **1-Lane Offset Staggering**: Supports single-lane and staggered port alignment on multi-lane transitions.
  - **Clipboard & Undo**: `Ctrl+C` / `Ctrl+V` copies and pastes selections with port latching at cursor; `Ctrl+Z` / `Ctrl+Y` undoes/redoes all mutations.

See also: [Ruler Tool, Circuit Solver, Dock & Preferences](moduslot-help://track_designer.ruler_solver_and_prefs).
