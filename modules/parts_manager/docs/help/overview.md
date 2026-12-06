# Parts Catalog & Blueprint Inspector

The **Parts Manager** module provides the authoritative Four-Layer slot car track catalog and dual 2D/3D technical blueprint inspector used across ModuSlot.

## Catalog Hierarchy

Parts are organized into a 3-tier inheritance hierarchy:

1. **Brand** (e.g., Scalextric, Carrera, Tomy AFX)
2. **Track System** (shared roadbed geometry, slot profile, rail spacing, and electrical baseline)
3. **Track Part / Boxed Set** (Layer 1–4 physical geometry, ports, guide slots, and electrical attributes)

## User Catalog Overlay (`~/.moduslot/catalog/`)

You can add custom track pieces or override bundled definitions by placing JSON files under `~/.moduslot/catalog/`. Custom entries that share a bundled SKU are safely namespaced with `user:` to prevent collisions.

## Reloading the Catalog

Press **`Ctrl+R`** (or click **Reload Catalog** on the toolbar) to rescan bundled and user catalog directories without restarting ModuSlot.
