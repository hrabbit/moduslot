# Home Dashboard Overview

The **Dashboard** is permanently anchored at the top of the Left Navigation Sidebar and serves as the landing hub when ModuSlot opens.

## Modular Summary Cards (`get_dashboard_widget()`)

In accordance with ModuSlot's zero-knowledge microkernel architecture, the Dashboard dynamically discovers and mounts summary cards contributed by any enabled module via `BaseModule.get_dashboard_widget()`:

- **Saved Tracks & Spaces**: Displays live counts of persisted `.moduslot` track layouts (`~/.moduslot/documents/tracks/`) and `.msspace` room diagrams (`~/.moduslot/documents/spaces/`), automatically refreshing whenever you save a document.
- **Quick-Launch Actions**: Click any module card's action button to jump directly to that module's workspace without losing state.
- **Catalog & Inventory Summaries**: Shows catalog part counts and physical inventory totals at a glance.

## System & Hardware Status Indicators

The Dashboard mirrors live platform health from ModuSlot's core services:

- **MQTT Broker Status**: Displays whether the embedded MQTT service on port `1883` is `connected`, `offline`, or `disconnected`, with quick access to **Preferences → MQTT Service**.
- **Active Modules**: Summarizes enabled vs. disabled modules and alerts you to any startup dependency or hardware driver issues.
- **Zero-Disruption Navigation**: Returning to the Dashboard never unloads active canvases or stops background hardware engines.
