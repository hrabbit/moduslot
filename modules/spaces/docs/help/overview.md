# Spaces & Room Boundary Designer

The **Spaces** module lets you draft accurate 2D room and table boundaries (`.msspace`) that serve as live underlays and overhang collision guides inside Track Designer and Sketcher.

## Select vs. Draw Modes

- **Draw Mode**: Click on the canvas to place consecutive wall vertices. Press **`Esc`** or right-click to finish an open chain, or click the starting handle to close the boundary polygon.
- **Select Mode**: Click segments or vertices to inspect dimensions in the **Space Properties** dock, drag vertices to reposition walls, or select closed loops.

## Handle Welding, Dissolving & Circular Arcs

- **Welding**: Dragging an endpoint onto another open endpoint welds them into a single shared vertex (enforcing manifold degree $\le 2$).
- **Dissolve vs. Hard Delete**: Dissolving removes a vertex while bridging its adjacent edges; hard deleting removes the vertex and its incident segments.
- **Circular Arc Bow Handle**: Drag the midpoint bow handle on any wall segment (or edit sagitta/radius in the Properties dock) to model curved tables and bay windows.

## Vector PDF Export

Export your finalized room boundary as a single-page scaled vector PDF blueprint from **File → Export PDF Blueprint**.
