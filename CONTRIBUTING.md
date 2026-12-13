# Contributing to ModuSlot

Thank you for contributing to ModuSlot! Please review `AGENTS.md` and `docs/ModuSlot_Module_Developer_Handbook.md` before opening a pull request.

## Code Quality Gates

All contributions must pass Ruff static analysis, formatting, and the Pytest coverage suite (`>= 90%`):

```bash
ruff check .
ruff format --check .
QT_QPA_PLATFORM=offscreen pytest --cov=src --cov=modules --cov-fail-under=90
```

## Documentation & Automated GitHub Wiki Sync

ModuSlot treats repository Markdown files as the **single source of truth** for documentation:

- **Framework & SDK Guides**: `docs/*.md`
- **Core Workbench Help**: `src/moduslot/docs/help/*.md`
- **Module Manuals, Specifications & Help**: `modules/<module_id>/docs/`

The GitHub Wiki is automatically mirrored from these directories on pushes to `main` (and on manual `workflow_dispatch` runs) via `.github/workflows/sync-wiki.yml` and `scripts/sync_wiki.py`.

> **First-Time Maintainer Setup**: Before the first Wiki sync workflow runs on a new GitHub repository, enable the **Wiki** feature in repository settings and create an initial page in the GitHub **Wiki** tab to initialize the `<repo>.wiki.git` repository. Auto-synced pages include a `<!-- moduslot-wiki-sync -->` header so stale pages are cleaned up automatically without touching manually authored Wiki-only pages.
