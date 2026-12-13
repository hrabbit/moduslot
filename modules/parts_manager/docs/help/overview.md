# Parts Catalog & 5-Tier Hierarchy

The **Parts Manager** is the authoritative catalog and technical blueprint inspector supplying track geometry to **Track Designer**, **Sketcher**, and **Inventory**.

## 5-Tier Catalog Hierarchy

Browse and filter parts in the left Catalog Tree across five canonical tiers:

1. **Tier 1 — Brands**: Manufacturer metadata (e.g., Scalextric, Carrera, Tomy AFX).
2. **Tier 2 — Track Systems**: Shared cascading defaults for roadbed width, thickness, slot profile, conductor rails, latch mechanism, surface finish, and electrical baseline.
3. **Tier 3 — Atomic Parts**: Individual track pieces (straights, curves, chicanes, crossovers, powerbases, borders) inheriting defaults from their parent Track System.
4. **Tier 4 — Assemblies**: Multi-part composite track assemblies.
5. **Tier 5 — Commercial Boxed Sets**: Official retail sets with full Bill-of-Materials (BOM) SKU counts.

Custom parts loaded from your user overlay are marked with a **`[ User ]`** badge in the catalog tree.

## Toolbar & Viewport Modes

| Control | Shortcut | Description |
| --- | --- | --- |
| **`[ 2D \| 3D \| Split ]`** | — | Segmented viewport switcher toggling between 2D CAD Schematic, 3D Isometric Extrusion (32° elevation, -60° azimuth), or side-by-side Split view. |
| **Open User Catalog Folder** | — | Opens `~/.moduslot/catalog/` in your system file manager. |
| **Reload Catalog** | `Ctrl+R` | Rescans bundled and user catalog directories and refreshes all downstream modules. |

## Preferences (`Preferences → Parts Manager`)

- **Dashboard Widget → Show widget on Dashboard**: Toggle whether the Parts Manager catalog summary card is displayed on the home Dashboard (updates live on save).

See also: [4-Layer Properties Dock & Custom User Catalog](moduslot-help://parts_manager.properties_and_custom_catalog).
