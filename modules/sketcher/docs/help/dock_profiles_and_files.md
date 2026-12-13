# Sketcher Properties, Profiles, Solver Parameters & Files

## Persistent Dock Header

Pinned above the tabs in the right-hand **Track Generator** dock:

- **`Profile:` Dropdown**: Switch active solver configuration profiles immediately (shows a `(Modified)` indicator when staged edits have not yet been saved).
- **`⚡ Generate Track`**: Launches the background `SolverWorker` (`QThread`) enforcing the Universal 2-Lane Rule and Strict Closed-Circuit Invariant.
- **Progress Bar & Stage Label**: Reports live solver progress and closure status.

## `Properties` Tab

- **Metrics Card**: Displays **Drawn Sketch Length**, **Generated Track Length**, and **Loop Closure Slop** ($\Delta d$ and $\Delta\theta$).
- **Track Opacity Slider**: Adjusts the opacity of the synthesized track overlay relative to your freehand strokes.
- **BOM Table**: Itemized Bill of Materials of catalog SKUs used in the generated circuit.
- **`🚀 Export to Track Designer`**: Hands the generated track directly to **Track Designer** for fine-tuning and electrical analysis. Generated tracks default to **Analog** mode (unless using a digital-only track system) and **Forward** flow direction (`metadata.track_mode` and `metadata.flow_direction`), both of which can be adjusted in Track Designer.

## `Profiles` Tab & Tunable Solver Parameters

- **Solver Strategy**: Choose between **`Sectional (Chunk-Based)`** and **`Continuous Chain`** (pinned at the top of the `Profiles` tab).
- **Profile Management**:
  - Built-in **`"Default"`** profile is protected against overwrite or deletion.
  - **6 Seeded Variance Presets** isolate strategy, aggressive/minimal de-jitter, tight hairpins & chicanes, strict table fit, and loose/experimental guardrails.
  - **`Save As...`**, **`Update`** (commits staged parameter edits to the active profile), **`Delete`**, and **`Restore Presets`**.
- **Parameter Groups**: **Grid**, **Drawing**, **Solver Pre-Processing / De-Jitter** (micro-step filter, periodic resampling, RDP sagitta clamp), **Tight-Feature Protection** (curvature gating, chicane inflection pinning), **Solver Guardrails & Closure**, plus **`Reset to Defaults`**.

## File Menu

- **New Sketch** (`Ctrl+N`), **Open...** (`Ctrl+O`), **Open Recent**, **Save** (`Ctrl+S`), and **Save As...** persist `.mssketch` files in `~/.moduslot/documents/sketches/`.

## Preferences (`Preferences → Sketcher`)

- Configure Grid, Drawing, Pre-Processing, Tight-Feature Protection, Solver Guardrails, and **Dashboard Widget → Show widget on Dashboard** to toggle the Sketcher summary card on the home Dashboard.
