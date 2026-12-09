# Preferences Dialog Reference

Open the Preferences dialog at any time via **Edit → ModuSlot Preferences** (`Ctrl+,`). Core settings tabs appear above the left sidebar separator, while enabled modules that provide configuration panels appear automatically below it.

## General Tab

- **Theme**: Switch between built-in visual styles and color modes (**Modern Dark**, **Modern Light**, and high-contrast variants) or select custom stylesheets placed in `~/.moduslot/themes/*.qss`.
- **Language**: Select the active UI language. Custom string overrides placed in `~/.moduslot/languages/<lang>/overrides.json` take highest priority.
- **Measurement Units**: Toggle between metric (**mm**) and imperial (**in**) display readouts across CAD canvases, rulers, and specification docks.
- **Enable Hardware OpenGL Canvas Acceleration** (`general.hardware_acceleration`, default `True`): Enables hardware-accelerated `QOpenGLWidget` viewports where supported. If the graphics driver or headless session cannot create an OpenGL context, ModuSlot automatically falls back to software rendering without crashing.

## Message service (MQTT) Tab

- **Host & Port**: Configure the bind address and TCP port (default `127.0.0.1:1883`) for the embedded Message service (MQTT broker) used by external hardware bridges and sensors.
- **Autostart on Launch**: Automatically starts the Message service when ModuSlot launches (can be overridden for a single run with `--no-mqtt`).
- **Live Connection Status**: Displays current service state (`Online`, `Offline`, `Connecting...`, `Error`) matching the grouped status bar Message service + Inspector control.
- **Message Inspector**: When the Message service is online, open the standalone **Message Inspector** pop-out window via **Tools → Message Inspector** or by clicking **Inspector** in the status bar to inspect live traffic or publish test payloads side-by-side with the main workspace. Both controls are disabled whenever the Message service is offline.

## Installed Modules Tab

- **Enable / Disable Modules**: Toggle individual modules on or off. If a module (or any enabled dependent module) has unsaved edits, ModuSlot prompts to save or discard before deactivating.
- **Module Inspector**: Displays module version, author, required `api_version`, SemVer `dependencies` / `soft_dependencies`, and any dependency or load error diagnostics.
- **Homepage / Repo (`url`)**: Clickable external link to the module's homepage or source repository when declared in `module.json`.
- **Check for Updates (`update_url`)**: Performs a non-blocking SemVer check against the module's remote HTTPS manifest and displays inline status (**Up to date** or a clickable **Update available** link).

## Module Settings Pages

Below the sidebar separator, each enabled module that implements `get_preferences_widget()` mounts its own dedicated settings tab (such as **Spaces**, **Track Designer**, **Sketcher**, and **Scalextric ARC PRO**). Changes are persisted when you click **OK** or **Apply**.
