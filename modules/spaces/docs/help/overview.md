# Spaces Modes, Topology & Cutouts

The **Spaces** module drafts exact 2D room and table boundaries (`.msspace`) that act as live underlays and overhang collision guides inside **Track Designer** and **Sketcher**.

## Toolbar Controls & Modes

- **`[ Select / Pan | Draw (Pen) ]`**: Switch between selecting/repositioning vertices and drafting new boundary chains.
- **`[ Grid ]`** & **`[ Snap ]`**: Toggle the background measurement grid and grid-intersection snapping.
- **`[ Zoom to Fit | Center on Space ]`**: Fit the full room boundary into view or center on the `(0, 0)` origin crosshair.
- **Exiting Pen Mode**: Right-click anywhere on the canvas or press **`Esc`** to exit Draw (Pen) mode cleanly.

## Editing & Manifold Topology

- **Degree $\le 2$ Rule**: Every vertex handle enforces manifold topology (at most two incident wall segments).
- **Handle Welding**: Dragging an open endpoint onto another open endpoint welds them into a single shared vertex to close loops seamlessly.
- **Segment Subdivision**: Double-click any wall segment to insert a new vertex handle at that point.
- **Dissolve vs. Hard Delete**:
  - **`Delete`** or **`Backspace`** (**Dissolve**): Removes the selected vertex while bridging its two neighboring vertices with a single continuous segment.
  - **`Shift+Delete`** (**Hard Delete**): Deletes the vertex and removes both incident wall segments.
- **Circular Arc Midpoint Bow Handle**: Drag the midpoint handle along any wall segment to bow it into an exact circular arc (for bay windows, curved tables, or L-shaped cutouts).

## Validation & Boolean Cutouts

- **Open / Invalid Loops**: Unclosed or self-intersecting chains render with a red warning highlight.
- **Valid Closed Loops**: Properly closed boundaries render with a filled interior.
- **Nested Cutouts & Pillars**: Drawing a closed loop completely inside an outer boundary automatically subtracts it as a Boolean hole (e.g., central room pillars or access wells).

See also: [Properties Dock, File Menu & Preferences](moduslot-help://spaces.properties_files_and_prefs).
