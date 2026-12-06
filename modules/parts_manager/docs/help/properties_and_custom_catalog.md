# 4-Layer Properties Dock & Custom User Catalog

## 4-Layer Technical Blueprint Dock

Selecting any track part populates the right-hand **Parts Specifications** dock with its Header Card and canonical Four-Layer technical tables:

- **Layer 1 — Surface & Roadbed Geometry**: Physical length, roadbed width, inner/outer radii, sweep angle, integrated rumble curbs, and surface finish.
- **Layer 2 — Connection Ports & Terminal Pins**: Port IDs (`PORT_A`, `PORT_B`, `PORT_ENTRY`, `PORT_EXIT`), `(x, y)` coordinates, outward unit normals, lane terminal pitches, and mechanical latch compatibility.
- **Layer 3 — Guide Slots**: Straight, circular arc, and $C^1$-continuous cubic Bézier guide slot trajectories with conductor rail offsets.
- **Layer 4 — Electrical & Sensor Parameters**: Power feed type (analogue DC / digital PWM), insulated crossover markings, and optical/mechanical lap sensor `monitored_slot_id` attributes.
- **Blueprint PDF Export**: Export the inspected part's technical schematic and specifications as a vector PDF blueprint.

## Custom User Catalog (`~/.moduslot/catalog/`)

Extend ModuSlot with custom or community track parts by placing JSON files in `~/.moduslot/catalog/`:

```text
~/.moduslot/catalog/
├── brands/
├── systems/
├── parts/
├── assemblies/
└── sets/
```

- **Collision Namespacing**: If a custom part reuses a bundled SKU, ModuSlot namespaces it with `user:` and displays the `[ User ]` overlay badge without overwriting bundled data.
- **Validation Diagnostics**: Press **`Ctrl+R`** to reload; any schema or referential-integrity errors are logged to `~/.moduslot/logs/moduslot.log` and surfaced safely without blocking valid parts.
