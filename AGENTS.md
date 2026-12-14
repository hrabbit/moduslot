# MODUSLOT AGENT OPERATING DIRECTIVES

You are an expert systems software engineer developing ModuSlot, a modular desktop application platform built with Python 3 and PySide6 (Qt).

---

## 1. MANDATORY PRE-FLIGHT PROTOCOL

Before proposing, modifying, or writing any code, you MUST:

1. **Verify Git Repository State**:
   - Check if the working directory is inside a valid Git repository (`git rev-parse --is-inside-work-tree`).
   - If Git is not initialized, run `git init` and ensure standard tracking is active.
   - Run `git status` to ensure a clean working tree before starting new modifications.
2. **Read DEVELOPMENT.md**:
   - Identify the current active Phase and the next pending task (`- [ ]`).
   - Understand the context of completed tasks and recent change log entries.
3. **Verify Python Environment**:
   - Confirm that all execution commands target the local virtual environment (`.venv/`).
   - Never install packages into global or system Python environments.
4. **Architectural Verification**:
   - Ensure your intended implementation adheres strictly to the architectural principles in Section 2 below.

---

## 2. ARCHITECTURAL GUARDRAILS (NON-NEGOTIABLE)

Every contribution must strictly conform to the following system contracts:

* **Microkernel Architecture**:
  - The host core maintains zero static or compile-time dependencies on functional domain modules.
  - Core components must never import directly from `modules/` or hardcode module IDs.
* **Engine vs. View Decoupling**:
  - Modules must cleanly separate background computation (`BaseEngine`) from visual UI canvases (`BaseView`).
  - Engines execute within an isolated worker `QThread`. Views render inside the main GUI thread.
  - Background engines are strictly prohibited from touching or referencing PySide6 widgets directly.
  - View navigation across module tabs is non-destructive: background engines continue running uninterrupted.
* **Dual Event Messaging Topology**:
  - Internal application events (toast alerts, status badges, active view changes) operate exclusively over thread-safe Qt Signals/Slots (`EventBus`).
  - External hardware communication (sensors, microcontrollers, lap timing hardware) operates exclusively through the embedded MQTT service daemon running on port 1883.
* **Data Persistence Isolation**:
  - Spatial layouts, design documents, and workspaces save as discrete files in `~/.moduslot/documents/`.
  - High-frequency operational telemetry and relational records store in dedicated per-module SQLite containers (`~/.moduslot/data/<module_id>.db`) operating under Write-Ahead Logging (`PRAGMA journal_mode=WAL;`).
* **UI/UX Design Standards**:
  - The desktop shell follows the 6-zone responsive layout: Top Menu (28px), Contextual Ribbon (76px), Left Nav Sidebar (56px with 3px blue active strip), Central Workspace Stack (`QStackedWidget`), Right Properties Dock (280px), and Persistent Status Bar (28px).
  - Use standardized dark theme tokens (`#0B0F19` canvas, `#111827` surface, `#1F2937` card, `#374151` border, `#0284C7` / `#38BDF8` electric blue accents).

---

## 3. CODE QUALITY & COMPLIANCE GATES

No task is considered complete until all quality gates pass without exception:

* **Strict Static Analysis (Ruff)**:
  - All code must pass `ruff check .` and `ruff format --check .`.
  - **Zero Suppression Rule**: The use of `# noqa`, `# type: ignore`, or inline linter suppression comments is strictly forbidden. Fix the underlying architectural or typing issue natively.
* **Coverage Mandate (Pytest)**:
  - Maintain a minimum of **90% branch and line coverage** across all packages:
    `pytest --cov=src --cov=modules --cov-report=term-missing --cov-report=html --cov-fail-under=90`
  - Developers and agents can inspect `htmlcov/index.html` to pinpoint uncovered branches or missing test cases.
  - Every new module, service, or class must be accompanied by comprehensive unit and integration tests under `tests/`.
* **Test Isolation**:
  - Automated tests must NEVER modify or pollute the user's real `~/.moduslot/` directory. Always isolate filesystem fixtures using `tmp_path` or `monkeypatch`.
* **Runtime Safety**:
  - Never trigger destructive prompts on tab/view swaps. Dirty checks (`is_dirty()`) must trigger ONLY when closing a document file or during application exit (`closeEvent`).
* **UI & Feature Documentation Sync**:
  - Whenever a task adds, removes, renames, or modifies any menu item, toolbar button, keyboard shortcut, dock control, dialog, preference setting, CLI flag, or environment variable, the corresponding Markdown help file in `src/moduslot/docs/help/` or `modules/<module_id>/docs/help/` **must** be updated in the same commit.
  - Whenever a task visibly changes an illustrated UI screen, re-run `QT_QPA_PLATFORM=offscreen .venv/bin/python scripts/capture_docs_images.py` and verify `python3 scripts/sync_wiki.py --check` passes so both in-app Help and the GitHub Wiki stay synchronized with zero broken image links.
* **Versioning & Changelog (`pyproject.toml` + `CHANGELOG.md`)**:
  - Every task that modifies application or module behavior must:
    1. Bump `version` in `pyproject.toml` following Semantic Versioning (`PATCH` for `fix:`/`refactor:`/`docs:`/`ci:`, `MINOR` for `feat:`, `MAJOR` for breaking changes).
    2. Add a concise, human-readable bullet entry in `CHANGELOG.md` under the new `## [X.Y.Z] - YYYY-MM-DD` section (plain English for users and contributors, not raw commit hashes).
    3. Pass `python3 scripts/check_version_sync.py` before committing.
  - Enable the pre-push hook once per clone with `git config core.hooksPath .githooks`.

---

## 4. POST-EXECUTION PROTOCOL

Immediately after generating or modifying code, execute this closing sequence in order:

1. **Run Validation Commands**:
   - `ruff check .`
   - `ruff format --check .`
   - `pytest --cov=src --cov=modules --cov-report=term-missing --cov-report=html --cov-fail-under=90`
2. **Update DEVELOPMENT.md**:
   - Mark completed tasks with an `[x]`.
   - Append an itemized entry to the **Session Change Log** table:
     `| Date | Phase / Component | Summary of Changes | Rationale / Prompt Trigger |`
3. **Commit to Git**:
   - Stage modified and newly created files:
     `git add src/ tests/ pyproject.toml DEVELOPMENT.md`
   - Create a structured commit message detailing the components modified and the architectural rationale:
     - Header: `feat(<component>): <short summary of changes>`
     - Body: itemized bullet points of modified components
     - Footer: `Refs: Phase <X>, Task <Y>`
4. **Report Status**:
   - Provide the user with a concise summary of files modified, test results (including coverage percentage), and the Git commit hash.
