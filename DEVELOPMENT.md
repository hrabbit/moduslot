# SlotForge Master Development Plan

## 1. Architectural Guardrails (Non-Negotiable)
- **GUI Framework**: PySide6 (Qt6).
- **Architecture**: Microkernel. The core has zero static knowledge of modules.
- **Threading**: Long-running engine tasks run on worker QThreads, completely decoupled from views.
- **Storage**: Project workspaces in `~/.slotforge/documents/`; high-frequency data in isolated `~/.slotforge/data/<module_id>.db` (WAL mode).
- **Messaging**: Internal UI events use Qt Signals/Slots (`EventBus`); external hardware communication uses the embedded MQTT daemon (port 1883).
- **Code Quality**: Ruff formatting/linting with ZERO `# noqa` suppressions allowed. Minimum 90% Pytest line/branch coverage.
- **Virtual Environment**: All execution and dependencies run inside Python venv.

---

## 2. Implementation Phases & Status

### Phase 1: Environment Bootstrapping & Core Foundations
- [x] Initialize Python venv and configure `pyproject.toml` (Ruff rules, Pytest coverage >= 90%).
- [x] Implement `slotforge.core.paths` (~/.slotforge/ cross-platform resolution and bootstrap).
- [x] Implement `slotforge.core.logger` (rotating log in ~/.slotforge/logs/).
- [x] Implement `slotforge.core.i18n` (3-tier translation pipeline with ~/.slotforge/languages/ overrides).
- [x] Implement `slotforge.core.theme` (QSS engine supporting built-in and ~/.slotforge/themes/).

### Phase 2: Event Relays & Storage Services
- [x] Implement `slotforge.services.event_bus` (Qt Signal/Slot toast, badge, and tab events).
- [x] Implement `slotforge.services.db` (Module SQLite connection factory, WAL mode, migration runner).
- [x] Implement `slotforge.services.mqtt_service` (embedded daemon, port 1883, IP binding, QoS support).

### Phase 3: Microkernel Contracts & Module Loader
- [x] Implement `BaseModule`, `BaseEngine`, and `BaseView` in `slotforge.modules.base`.
- [x] Implement `slotforge.modules.loader` (directory scanner for bundled and `~/.slotforge/modules/`, dynamic loading, worker `QThread` lifecycle).
- [x] Implement dependency resolution in `slotforge.modules.loader` (SemVer dependency checking, topological sort, cycle detection, and failure isolation).

### Phase 4: Desktop Shell UI (PySide6)
- [x] Implement `MainWindow` (6-zone responsive layout in `slotforge.ui.main_window`).
- [x] Implement `nav_sidebar.py` (56px vertical nav bar with 3px blue active strip).
- [x] Implement `ribbon.py` (76px contextual action bar).
- [x] Implement Right Properties Dock (280px dockable/floatable properties panel in `MainWindow`).
- [x] Implement `status_bar.py` (active module chip, engine badges, MQTT LED globe indicator).
- [x] Implement `inspector_drawer.py` (slide-out MQTT telemetry drawer).
- [x] Implement `toast.py` (acrylic floating notifications).
- [x] Implement Preferences dialog (General, MQTT, Modules ordering, Module preferences).

### Phase 5: Bundled Modules & End-to-End Integration
- [x] Implement reference `track_designer` module (`module.json`, `models.py`, `engine.py`, `view.py`, `module.py`, magnetic snapping, loop closure validation, and tests).
- [x] Implement reference `race_manager` module (`module.json`, `models.py`, `migrations.py`, `engine.py`, `view.py`, `module.py`, optical lap timing, MQTT bridge, SQLite persistence, and tests).
- [x] Implement default `dashboard` module (`module.json`, `i18n/en.json`, `engine.py`, `view.py`, `module.py`, permanent top `NavSidebar` anchor, and tests).
- [x] Implement safe application exit protocol (`is_dirty()` queries on closeEvent).
- [x] Final end-to-end integration test suite verifying 90% coverage.

### Phase 9: SemVer Dependency Resolver & Runtime Venv Manager
- [x] Implement `slotforge.core.resolver` (`DependencyResolver` with SemVer range/caret/tilde specifiers, cycle detection, topological sort, and optional dependency handling).
- [x] Implement `slotforge.core.venv_manager` (`VenvManager` creating `~/.slotforge/venv/`, pip subprocess provisioning with failure containment, and `site.addsitedir` mounting).
- [x] Integrate `DependencyResolver` and `VenvManager` into `ModuleManager` (`slotforge.modules.loader`) with topological `load_all()` and automatic disabling on provisioning failure.

### Phase 10: End-to-End System Integration, CLI Harness & Lifecycle Packaging
- [x] Implement `SlotForgeApplication(QApplication)` in `slotforge.core.app` (application metadata, global `sys.excepthook` logging + error toast relay, idempotent `safe_shutdown()` wired to `aboutToQuit` with engine/MQTT/SQLite WAL checkpoint/log flush teardown).
- [x] Enhance CLI harness & bootstrap entrypoint in `slotforge.__main__` (`--config-dir`, `--debug`, `--theme`, `--no-mqtt`, `--version`, full core service initialization, topological module mounting).
- [x] Create cross-platform developer setup automation scripts (`scripts/setup.sh`, `scripts/setup.bat`).
- [x] Implement comprehensive End-to-End lifecycle integration test suite (`tests/test_integration/test_e2e_lifecycle.py`) verifying boot/mount, non-destructive sidebar navigation, dirty save/cancel/accept exit, and worker `QThread`/SQLite/log cleanup.

### Phase 11: Universal Parts Catalog & Technical Blueprint Inspector (`parts_manager`)
- [x] Create `modules/parts_manager/module.json`, `modules/parts_manager/i18n/en.json`, and `modules/parts_manager/geometry.py` bridging `libs/engine/core/primitives.py`.
- [x] Implement decoupled `PartsManagerEngine` (`modules/parts_manager/engine.py`) with two-tier bundled/user catalog scanning, `user:` collision namespacing, Brand/Scale/System/Category indexing, public query APIs, and 4-layer topology/referential integrity validation.
- [x] Implement `PartsManagerView` (`modules/parts_manager/view.py`) with filterable catalog tree, Dual 2D CAD Schematic / 3D Isometric Extrusion (elev 32°, azim -60°) canvases, mode toggles, and contextual ribbon groups.
- [x] Implement `PartsSpecificationsDock` (`modules/parts_manager/dock.py`) displaying Header Card and canonical Layer 1–4 technical blueprint tables.
- [x] Implement `PartsManagerModule` (`modules/parts_manager/module.py`) and wire downstream `track_designer` catalog lookup via `ModuleManager.get_module("parts_manager").get_engine().get_catalog()`.
- [x] Implement unit and `pytest-qt` UI tests under `tests/test_modules/test_parts_manager/` verifying >= 90% coverage.

---

## 3. Session Change Log & Decision History
<!-- AGENT MUST APPEND EVERY CHANGE HERE UPON COMPLETION -->
| Date | Phase / Component | Summary of Changes | Rationale / Prompt Trigger |
| :--- | :--- | :--- | :--- |
| YYYY-MM-DD | Setup | Initialized repository schema | Initial architecture sign-off |
| 2026-11-25 | Phase 1 / Core Foundations | Created `.gitignore`, `pyproject.toml`, `.venv`, `slotforge.core.paths`, CLI `--config-dir`/`--version` entrypoint in `slotforge.__main__`, and unit tests | Phase 1 Step 1 bootstrapping, runtime path resolution, and CLI override |
| 2026-11-25 | Phase 1 / Logger & i18n | Implemented `slotforge.core.logger` (5MB rotating file + stream handlers, `slotforge.*` hierarchy) and `slotforge.core.i18n` (3-tier resolution with bundled `assets/i18n/en.json`), plus isolated unit tests (100% coverage) | Phase 1 Step 2 logging and internationalization subsystems |
| 2026-11-25 | Phase 1 / Theme Manager | Implemented `slotforge.core.theme` (`ThemeManager` with `Modern Dark`, `Modern Light`, `High Contrast`, user `.qss` discovery, live `apply_theme` + `theme_changed` signal) and unit tests (100% coverage), completing Phase 1 | Phase 1 Step 3 QSS theme engine and Phase 1 completion |
| 2026-11-25 | Phase 2 / Event Bus & DB | Implemented `slotforge.services.event_bus` (`EventBus` Qt Signal/Slot singleton) and `slotforge.services.db` (`DatabaseManager` WAL-mode connection pool and atomic migration runner), plus unit tests (100% coverage) | Task 04 Phase 2 internal messaging and isolated SQLite persistence |
| 2026-11-25 | Phase 2 / MQTT Service | Implemented `slotforge.services.mqtt_service` (`MqttService`, `MqttMessage`, `MqttConfig`, bounded telemetry history ring buffer, `EventBus` status/toast bridge, `activity_tick`), plus mocked unit tests (100% coverage), completing Phase 2 | Task 05 external MQTT hardware bridge and Phase 2 completion |
| 2026-11-25 | Phase 3 / Module Contracts | Implemented `ModuleMetadata`, `ModuleState`, `BaseEngine`, `BaseView`, and `BaseModule` in `slotforge.modules.base`, plus worker `QThread` and non-destructive tab switching tests (100% coverage) | Task 06 Phase 3 microkernel contracts and module base classes |
| 2026-11-25 | Phase 3 / Module Loader | Implemented `ModuleManager` in `slotforge.modules.loader` (manifest discovery, SemVer topological dependency resolver, cycle/missing-dep rejection, dynamic `importlib` loading, `i18n/` registration, worker `QThread` lifecycle, and teardown), plus unit/integration tests (99.58% total coverage), completing Phase 3 | Task 07 Phase 3 dynamic module loader and Phase 3 completion |
| 2026-11-25 | Phase 4 / Shell Widgets | Implemented `NavSidebar` (56px rail, 3px `#38BDF8` active strip), `ContextualRibbon` (76px dynamic action bar), `AppStatusBar` (28px bar with EventBus badges, MQTT LED + flicker, Inspector toggle, memory badge), and `ToastManager` (bottom-right fade-in/auto-dismiss overlay), plus UI tests (99.48% total coverage) | Task 08 Phase 4 desktop shell custom UI widgets |
| 2026-11-25 | Phase 4 / Main Window & Bootstrap | Implemented `MessageInspectorDrawer`, 6-zone `MainWindow` with non-destructive module switching and dirty-view `closeEvent` protocol, full CLI application bootstrap in `slotforge.__main__`, and UI/CLI test suites | Task 09 Phase 4 main window shell, telemetry drawer, and application bootstrap |
| 2026-11-25 | Phase 5 / Reference Module (`track_designer`) | Implemented `modules/track_designer/` (`module.json`, `models.py` piece catalog & `CircuitGraph`, decoupled `TrackDesignerEngine` with undo/redo & snap math, 2D `TrackDesignerView` with grid/snapping/ribbon/dock/JSON save-load, and `TrackDesignerModule` entry point) plus unit and `pytest-qt` test suites | Task 10 Phase 5 reference Track Designer module demonstrating microkernel Engine/View decoupling |
| 2026-11-25 | Phase 6 / Preferences & Config Persistence | Implemented thread-safe atomic `ConfigManager` (`slotforge.core.config`), 4-tab modal `PreferencesDialog` (`GeneralTab`, `MqttTab`, `ModulesTab`, `ModulePreferencesTab` in `slotforge.ui.preferences`), live `EventBus`/`ThemeManager`/`I18nManager`/`NavSidebar` propagation, `Edit -> Preferences` (`Ctrl+,`) and sidebar gear integration, plus unit & `pytest-qt` tests (98.61% total coverage) | Task 11 Phase 6 preferences system architecture and configuration persistence |
| 2026-11-25 | Phase 7 / Reference Module (`race_manager`) | Implemented `modules/race_manager/` (`module.json`, `models.py`, `migrations.py`, decoupled `RaceManagerEngine` with MQTT `slotforge/hardware/lane/#` bridge, optical debouncing, precision lap clock, WAL-mode SQLite persistence & EventBus telemetry, multi-lane `RaceManagerView` with ribbon controls, `RacePropertiesWidget` dock & CSV export, and `RaceManagerModule` entry point) plus unit & `pytest-qt` tests (97.59% total coverage across `src` and `modules`) | Task 12 Phase 7 reference Race Manager & Telemetry module |
| 2026-11-25 | Phase 8 / Default Module (`dashboard`) | Implemented `modules/dashboard/` (`module.json`, `i18n/en.json`, decoupled `DashboardEngine` scanning recent tracks, querying `race_manager.db` stats, and tracking MQTT/EventBus health, dark-card `DashboardView` with Quick Launch, System Health, Recent Tracks, Leaderboard, ribbon actions, and system info dock, and `DashboardModule` entry point), added permanent top-anchor pinning for `dashboard` in `NavSidebar`/`MainWindow`, plus unit & `pytest-qt` tests (97.67% total coverage across `src` and `modules`) | Task 13 Phase 8 default Application Dashboard module and permanent top sidebar anchor |
| 2026-11-25 | Phase 9 / Core Resolver & Venv Manager | Implemented `DependencyResolver` (`src/slotforge/core/resolver.py`) with SemVer range/caret/tilde/compatible specifiers, DFS cycle detection, topological sorting, and optional dependency support; implemented `VenvManager` (`src/slotforge/core/venv_manager.py`) managing `~/.slotforge/venv/`, pip subprocess provisioning with failure containment, and `site.addsitedir` mounting; added `get_user_dir()`/`get_venv_dir()` in `paths.py`; integrated both into `ModuleManager` (`src/slotforge/modules/loader.py`) with `load_all()` and automatic disabling on dependency/provisioning failures; added unit & integration tests (143 passed, 97.43% total coverage across `src` and `modules`) | Task 14 Phase 9 SemVer dependency resolver, runtime venv manager, and loader integration |
| 2026-11-25 | Phase 10 / Lifecycle, CLI & E2E Packaging | Implemented `SlotForgeApplication` (`src/slotforge/core/app.py`) with application metadata (`SlotForge 1.2.0`), global `sys.excepthook` crash logging + EventBus error toast relay, and idempotent `safe_shutdown()` connected to `aboutToQuit` (tearing down module engines, stopping MQTT, checkpointing/closing SQLite WAL connections, and flushing logs); enhanced CLI entrypoint (`src/slotforge/__main__.py`) with `--debug`, `--theme`, `--no-mqtt`, `--config-dir`, and `--version`; updated `ModuleManager` (`src/slotforge/modules/loader.py`) to discover workspace bundled modules and invoke `module.initialize()`; added `scripts/setup.sh` and `scripts/setup.bat`; added `tests/test_core/test_app.py` and `tests/test_integration/test_e2e_lifecycle.py` | Task 15 Phase 10 end-to-end system integration, CLI harness, and lifecycle packaging |
| 2026-11-25 | Bug Fixes / Preferences Dialog UI & Registry | Fixed `QGroupBox` and `QGroupBox::title` QSS spacing in `src/slotforge/core/theme.py` (`margin-top: 18px`, `padding-top: 12px`, `subcontrol-origin: margin`, plus `QLineEdit:disabled` dimming); converted `MqttTab` (`src/slotforge/ui/preferences/mqtt_tab.py`) to a checkable `QGroupBox` (`Enable Embedded MQTT Broker`) with proper margins (`16, 24, 16, 16`) and spacing (`12`), removed redundant inner checkbox, and wired `currentTextChanged` to enable/disable and clear `custom_ip_edit` for non-Custom presets; wired `ModuleManager` and `ConfigManager` directly into `ModulesTab` (`src/slotforge/ui/preferences/modules_tab.py`) and `PreferencesDialog` (`src/slotforge/ui/preferences/dialog.py`) with automatic discovery fallback, `showEvent` population, and `itemSelectionChanged`/`currentItemChanged` metadata inspector updates; expanded `tests/test_ui/test_preferences.py` (157 passed, 96.97% total coverage) | Task 16 bug fixes for `bug001.png` (MQTT tab QGroupBox title overlap & Custom IP state) and `bug002.png` (Modules tab empty registry & metadata inspector) |
| 2026-11-25 | MQTT Auto-Start & Bootstrap | Added `auto_start`, `bind_interface`, and `custom_ip` defaults to `DEFAULT_CONFIG["mqtt"]` in `src/slotforge/core/config.py`; added `auto_start_checkbox` ("Start MQTT service automatically on application startup") inside `MqttTab.broker_group` (`src/slotforge/ui/preferences/mqtt_tab.py`) with group-toggle synchronization and config round-tripping; updated `MqttService.start()` (`src/slotforge/services/mqtt_service.py`) to return a `bool` success status and accept optional `host`/`port` overrides; fixed `bootstrap_application()` (`src/slotforge/__main__.py`) to evaluate `mqtt.enabled`, `mqtt.auto_start`, and `--no-mqtt` after `MainWindow` initialization so `AppStatusBar` and `ToastManager` reflect live connection status and emit warning toasts on startup failure; expanded preferences, MQTT service, and E2E lifecycle tests (160 passed, 97.09% total coverage) | Task 17 MQTT auto-start preference setting and startup service bootstrap fix |
| 2026-11-25 | Testing & Coverage Harness | Configured permanent HTML coverage report generation (`htmlcov/`) and 90% branch/line coverage enforcement across `src` and `modules` in `pyproject.toml` (`[tool.pytest.ini_options]`, `[tool.coverage.run]`, `[tool.coverage.html]`); updated `.gitignore` with explicit `.coverage` and `.coverage.*` entries alongside `htmlcov/` and `.pytest_cache/`; updated `AGENTS.md` (Sections 3 & 4) and `scripts/setup.sh` / `scripts/setup.bat` with full coverage & HTML report flags; verified 160 passed tests at 97.09% coverage with `htmlcov/index.html` generated | Task 18 permanent HTML coverage reports and 90% threshold enforcement |
| 2026-11-25 | Phase 11 / `parts_manager` & `track_designer` | Implemented `modules/parts_manager/` (`module.json`, `i18n/en.json`, `geometry.py` domain primitives bridge, thread-safe `PartsManagerEngine` with two-tier bundled/user catalog scanning, `user:` collision namespacing, multi-facet indexing, query APIs, and 4-layer topology validator, `PartsManagerView` with filterable catalog tree, Dual 2D CAD Schematic / 3D Isometric Extrusion at elev 32° azim -60° canvases, view mode toggles & ribbon groups, `PartsSpecificationsDock` reproducing Layer 1–4 technical blueprint tables, and `PartsManagerModule` coordinator); added `paths.get_bundled_modules_dir()` and `BaseModule.get_engine()`; integrated `track_designer` with dynamic `ModuleManager` lookup of `parts_manager`; added unit & `pytest-qt` tests in `tests/test_modules/test_parts_manager/` (169 passed, 95.16% total branch/line coverage) | Task 19 Phase 11 Universal Parts Catalog & Technical Blueprint Inspector |
| 2026-11-25 | Bug Fixes / Module Loader & MQTT Auto-Start | Updated `_resolve_entry_point` and `_instantiate_module` in `src/slotforge/modules/loader.py` to resolve dotted package, relative, colon-only, and direct `.py` entry points locally inside `module_dir`, ensure package import roots on `sys.path`, and load via `modules.<id>.<submodule>` specs so all 4 bundled modules (`dashboard`, `parts_manager`, `race_manager`, `track_designer`) load reliably without repo root on `sys.path`; updated `MqttService.start()` (`src/slotforge/services/mqtt_service.py`), `AppStatusBar` (`src/slotforge/ui/widgets/status_bar.py`), and `bootstrap_application()` (`src/slotforge/__main__.py`) to retry briefly and gracefully transition to `offline` (amber `#F59E0B` LED; slate `#374151` disconnected) on `ConnectionRefusedError` without aborting startup; added unit & E2E tests (173 passed, 95.01% total branch/line coverage) | Task 20 bug fixes for `bug003.txt` (module discovery entry point resolution & MQTT connection refusal handling) |
