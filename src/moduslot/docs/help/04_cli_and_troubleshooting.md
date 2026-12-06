# CLI Commands, Environment Variables & Troubleshooting

## Launching ModuSlot

Launch the desktop workbench from your virtual environment using either entry point:

```bash
python -m moduslot [options]
moduslot [options]
```

| Flag | Description |
| --- | --- |
| `-c`, `--config-dir PATH` | Override the default `~/.moduslot` runtime directory. |
| `--debug` | Enable `DEBUG` log level and verbose terminal logging. |
| `--theme NAME` | Override the configured UI theme at launch (e.g., `'Modern Light'`). |
| `--no-mqtt` | Launch without starting the embedded MQTT hardware bridge. |
| `--no-gui` | Initialize runtime directories and core services headlessly and exit. |
| `-v`, `--version` | Print the ModuSlot version and exit. |

## Scaffolding Third-Party Modules (`init-module`)

Bootstrap a standalone, test-ready third-party module repository without launching Qt:

```bash
python -m moduslot init-module <module_id> [options]
```

| Flag | Description |
| --- | --- |
| `module_id` | Required lowercase `snake_case` identifier (e.g., `lap_analytics`). |
| `--dir PATH` | Target workspace directory (default: `./moduslot-<module-slug>`). |
| `--name TEXT` | Human-readable display name for `module.json`. |
| `--author TEXT` | Author name recorded in `module.json`. |
| `--description TEXT` | Short module description. |
| `--url URL` | Optional homepage or repository URL. |
| `--update-url URL` | Optional HTTPS manifest URL for SemVer update checks. |
| `--icon TEXT` | Optional icon name (default: `puzzle`). |
| `--no-view` | Generate a headless module (`has_view: false`, `get_view()` returns `None`). |
| `--symlink` | Create a symlink at `<moduslot-home>/modules/<module_id>` pointing to `<target_dir>/<module_id>`. |
| `--moduslot-home PATH` | Override `~/.moduslot` when creating a module symlink. |
| `--force` | Overwrite an existing non-empty target directory or existing symlink. |

## Environment Variables

| Variable | Effect |
| --- | --- |
| `MODUSLOT_HOME` | Override the `~/.moduslot` runtime root directory. |
| `MODUSLOT_CONFIG` | Override the path to `config.json`. |
| `MODUSLOT_DEBUG=1` | Enable verbose `DEBUG` logging. |
| `MODUSLOT_HEADLESS=1` | Run headlessly without launching the desktop GUI. |
| `MODUSLOT_NO_OPENGL=1` | Force software canvas rendering instead of hardware OpenGL. |
| `QT_QPA_PLATFORM=offscreen` | Run Qt in offscreen mode for headless CI and automated tests. |
| `QT_OPENGL=software` | Request Qt software OpenGL backend. |

## Troubleshooting

- **Inspecting Logs**: Check `~/.moduslot/logs/moduslot.log` (or run with `--debug`) for module discovery, dependency resolution, and runtime errors.
- **OpenGL / `QRhiGles2` Context Failures**: If canvases fail to render under remote desktop, VM, or outdated GPU drivers, uncheck **Enable Hardware OpenGL Canvas Acceleration** in **Preferences → General** or launch with `MODUSLOT_NO_OPENGL=1`.
- **Blocked Module Dependencies**: Open **Preferences → Installed Modules** to inspect missing or incompatible SemVer dependency diagnostics.
- **`VenvManager` Package Provisioning Failures**: Third-party `python_dependencies` are installed into `~/.moduslot/venv/`. Check network connectivity and `moduslot.log` if a module is automatically disabled during dependency provisioning.
