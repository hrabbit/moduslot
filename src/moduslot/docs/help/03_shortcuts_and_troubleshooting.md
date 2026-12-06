# Shortcuts & Troubleshooting

## Global Keyboard Shortcuts

| Shortcut | Action |
| --- | --- |
| `F1` | Open **ModuSlot Help** (context-sensitive to the active module) |
| `Ctrl+,` | Open **ModuSlot Preferences** |
| `Ctrl+Alt+T` | Toggle the top **Toolbar** |
| `F11` | Toggle **Fullscreen** mode |
| `Ctrl+Q` | Exit ModuSlot safely (prompts for unsaved changes) |

## Diagnostic Logs

If you encounter unexpected behavior or module load issues, inspect the rotating application log at:

```text
~/.moduslot/logs/moduslot.log
```

Launch with `--debug` (`python -m moduslot --debug`) to enable verbose diagnostic logging.

## Graphics & OpenGL Fallback

If your GPU driver or remote session does not support hardware OpenGL contexts, disable **Enable Hardware OpenGL Canvas Acceleration** in **Preferences → General**, or launch with:

```bash
MODUSLOT_NO_OPENGL=1 python -m moduslot
```
