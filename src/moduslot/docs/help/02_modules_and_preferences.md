# Modules & Preferences

ModuSlot uses a zero-knowledge microkernel architecture where features are provided by modular plugins.

## Managing Modules

Open **Edit → ModuSlot Preferences** (`Ctrl+,`) and select **Installed Modules**:

- **Enable / Disable**: Toggle individual modules on or off. If a module has unsaved work, ModuSlot prompts you before deactivating it.
- **Dependencies**: Required and optional SemVer module dependencies are resolved automatically at startup.
- **Check for Updates**: Modules that declare an `update_url` in `module.json` can be checked for newer releases directly from the inspector pane.

## General & MQTT Preferences

- **General**: Configure UI theme (Modern Dark / Light), language, and hardware OpenGL canvas acceleration.
- **MQTT Service**: Configure the embedded MQTT broker host, port (`1883`), and auto-start behavior for external hardware bridges.
- **Module Settings**: Enabled modules that provide a preferences panel appear automatically in the left sidebar of the Preferences dialog.
