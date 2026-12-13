# Physical Inventory Management & Export

The **Inventory** module tracks the physical slot car track pieces you own in an isolated WAL-mode SQLite database (`~/.moduslot/data/inventory.db`), merged live against the **Parts Manager** catalog.

## Summary Banner

The top summary banner updates in real time as you adjust stock counts:

- **Total Pieces Owned**: Sum of all track piece quantities in your collection.
- **Unique Track SKUs**: Number of distinct catalog part numbers with quantity $> 0$.
- **Top Brand**: Manufacturer representing the largest share of your owned inventory.

## Filtering & View Modes

- **`[ In My Inventory Only ]` vs. `[ Full Catalog / Add Pieces ]`**: Segmented toggle switching between parts you currently own and the full catalog so you can add new pieces effortlessly.
- **Live Search (`Ctrl+F`)**: Filter instantly by SKU, part name, brand, location, or notes.
- **Multi-Facet Dropdowns**: Filter simultaneously by **Brand**, **Track System**, **Scale**, and **Category**.

## Editing Stock & Inspecting Blueprints

- **Quantity Controls**: Adjust counts inline using **`[-]`**, the numeric **`QSpinBox`**, **`[+]`**, **`[+2]`**, and **`[+4]`** quick-increment buttons, with live `Qty: N` badges and 2D vector thumbnails.
- **Location & Notes**: Click directly into the **Location** (e.g., `"Bin A2"`) or **Notes** cells to record storage details.
- **`[ View Blueprint ]`**: Jumps directly to the selected SKU's 4-layer technical blueprint in **Parts Manager**.

## Inventory Export Dialog

Click **Export Inventory** to open the **Inventory Export Dialog** and save reports to `~/.moduslot/exports/`:

- **Format**: Excel-compatible **UTF-8 BOM CSV** (`.csv`) or metadata-rich **JSON** (`.json`).
- **Scope & Filters**: Export either **In-Stock Only** or **Full Catalog**, with optional **Brand** and **Scale** filters.

## Preferences (`Preferences → Inventory`)

- **Dashboard Widget → Show widget on Dashboard**: Toggle whether the Inventory summary card is displayed on the home Dashboard (updates live on save).
