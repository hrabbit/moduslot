# Spaces Properties Dock, File Menu & Preferences

## Space Properties Dock & Segment Mini Preview

Selecting any wall segment activates the right-hand **Space Properties** dock:

- **Length, Angle & Bow / Radius Inputs**: Enter exact numeric values to resize or curve a wall segment.
- **Interactive Mini Preview**: Displays the selected segment's orientation and highlights which endpoint is anchored during edits.
- **`[ Flip Anchor ]`**: Toggles which endpoint remains fixed when applying a new length or angle.
- **`[ Apply ]` / `Enter`**: Commits the prospective geometry change onto the `QUndoStack` (reversible via `Ctrl+Z` / `Ctrl+Y`).

## File Menu & Shortcuts

| Action | Shortcut | Description |
| --- | --- | --- |
| **New Space** | `Ctrl+Shift+N` | Start a blank room boundary canvas (prompts if current space is dirty). |
| **Open Space...** | `Ctrl+Shift+O` | Open an existing `.msspace` or `.json` space file from `~/.moduslot/documents/spaces/`. |
| **Open Recent** | — | Reopen recently used space documents. |
| **Save Space** | `Ctrl+S` | Save the active space; automatically normalizes its bounding-box center to `(0, 0)` and notifies **Track Designer** via `EventBus.space_saved`. |
| **Save Space As...** | `Ctrl+Shift+S` | Save a copy under a new filename. |
| **Export as PDF...** | `Ctrl+Shift+P` | Export a single-page scaled vector PDF blueprint with dimension annotations. |
| **Open Spaces Folder** | — | Open `~/.moduslot/documents/spaces/` in your system file manager. |

## Spaces Preferences (`Preferences → Spaces`)

Configure default **Grid Spacing**, custom **Fill** and **Stroke** colors for valid boundaries, cutouts, and selection highlights, and **Dashboard Widget → Show widget on Dashboard** to toggle the Spaces summary card on the home Dashboard.
