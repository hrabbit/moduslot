# Changelog

All notable user-facing changes to **ModuSlot** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to **Semantic Versioning (`MAJOR.MINOR.PATCH`)**:

- **`MAJOR` (`X.0.0`)**: Breaking changes to core module APIs, file schemas, or major milestone releases.
- **`MINOR` (`x.Y.0`)**: New features or capabilities.
- **`PATCH` (`x.y.Z`)**: Bug fixes, documentation updates, and maintenance improvements.

## [Unreleased]

## [1.4.1] - 2026-12-14

### Fixed
- **About Dialog**: Removed unescaped `&` Qt mnemonic from the license viewer toggle button in `AboutDialog` (`src/moduslot/ui/about_dialog.py` and `src/moduslot/assets/i18n/en.json`) so it renders cleanly as `"Show License Exception"` / `"Hide License Exception"` without a stray underscore.

## [1.4.0] - 2026-12-14

### Added
- **Inline i18n Help Summaries & Click-Through Help (`HelpLinkButton`)**: Added reusable `HelpLinkButton` (`?` icon) and `attach_help_tooltip` / `attach_help_tooltip_key` helpers (`src/moduslot/ui/widgets/help_link.py`), wired `EventBus.help_requested(topic_id)` into `MainWindow` with legacy-safe topic fallbacks in `HelpDialog`, rolled out localized i18n tooltips and `?` help links across Preferences, Track Designer, ESP32 Relay, Scalextric ARC PRO, Carrera Digital, and IO Simulator, updated the Module Developer Handbook and Third-Party SDK Guide, and extended `scripts/sync_wiki.py --check` to validate declared `HelpLinkButton` / `help_requested` topic IDs without failing on legacy modules.

## [1.3.0] - 2026-12-14

### Added
- **Illustrated In-App Help & GitHub Wiki**: Added relative `images/` resolution and responsive image clamping to the in-app Help Browser (`HelpDialog`), reorganized the GitHub Wiki `Home` and `_Sidebar` into clear End-User vs. Developer sections, mirrored core and module help images into Wiki `assets/`, added `scripts/capture_docs_images.py` for deterministic headless UI captures, and enforced broken-image validation via `scripts/sync_wiki.py --check` in CI and `.githooks/pre-push`.

## [1.2.0] - 2026-12-13

### Added
- **Track Designer**: 2D CAD layout editor with terminal snapping, circuit closure & reachability analysis, analog/digital track mode locking, flow-direction overlays & conflict detection, CAD measurement ruler, piece-level and global track-level `Sensors` tabs (`start_lights`, `flag_indicator`, `power_relay`, `marshal_pause`, `race_control`, `car_control`, `position_tower`).
- **Parts Manager & Inventory**: Multi-brand, multi-scale 4-layer track catalog with 2D/3D/Split inspection, user catalog overlays, physical stock tracking, and filtered CSV/JSON exports.
- **Spaces & Sketcher**: Room/table boundary designer with scaled PDF export and freehand track sketcher with profile presets and direct Track Designer hand-off.
- **Hardware Bridges & I/O Simulator**: Headless `carrera_digital` (USB Serial, multi-device `bleak` AppConnect® BLE, Virtual CU), `scalextric_arc_pro` (BLE & Virtual), `esp32_relay` (MQTT bridge with `Marshal Pause / Resume`), and tabbed `iosimulator` built on the standardized `IoDiscoveryRegistry` contract.
- **Dashboard & Preferences**: Zero-knowledge modular Dashboard with per-module **Show widget on Dashboard** visibility preferences and live refresh.
- **Integrated Help, CLI Scaffolder & Licensing**: Searchable modeless Help Browser (`F1`), `python -m moduslot init-module` third-party workspace scaffolder, automated GitHub Wiki sync workflow, GNU GPLv3 licensing with `LICENSE-EXCEPTION`, theme-aware `About ModuSlot` dialog, and SemVer/`CHANGELOG.md` pre-push verification.
