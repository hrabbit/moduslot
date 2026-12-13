# Menus, Shortcuts & Help Browser

## Top-Level Menus

ModuSlot provides five static top-level menus in the main window. Whenever you switch to a module, the host shell dynamically injects that module's contextual menu actions and removes them cleanly when you navigate away:

| Menu | Built-in Shell Actions | Dynamic Module Injections |
| --- | --- | --- |
| **File** | **Exit** (`Ctrl+Q`) | Module document actions (`New`, `Open`, `Open Recent`, `Save`, `Save As`, `Export`, `Open Folder`) inserted above **Exit**. |
| **Edit** | **ModuSlot Preferences** (`Ctrl+,`) | Module edit actions (`Undo`, `Redo`, `Copy`, `Paste`, `Delete`). |
| **View** | **Toolbar** (`Ctrl+Alt+T`), **Status Bar**, **Fullscreen** (`F11`) | Active module dock visibility toggles (e.g., **Parts Palette**, **Track Properties**). |
| **Tools** | **Reload Modules**, **Message Inspector** | Module-specific utility actions. |
| **Help** | **ModuSlot Help** (`F1`), **About ModuSlot** (GPLv3 notices & license viewer) | Optional module help actions. |

## Global Keyboard Shortcuts

| Shortcut | Scope | Action |
| --- | --- | --- |
| `F1` | Application | Open **ModuSlot Help** context-sensitively to the currently active module. |
| `Ctrl+,` | Application | Open **ModuSlot Preferences**. |
| `Ctrl+Alt+T` | Application | Show or hide the top **Toolbar**. |
| `F11` | Application | Toggle **Fullscreen** window mode. |
| `Ctrl+Q` | Application | Exit ModuSlot safely (with unsaved-change prompts). |

## Using the Unified Help Browser

Pressing **`F1`** or selecting **Help → ModuSlot Help** opens the modeless Help Browser so you can read documentation side-by-side with your workspace:

- **Context-Sensitive Opening**: Automatically navigates to the currently active module's contextual topic (or **Getting Started** if no module-specific help is active).
- **Live Search Bar**: Filter all core and module topics in real time across titles, keywords, and Markdown body content; clear the search box to restore the full tree.
- **Back / Forward History**: Use **`← Back`** and **`Forward →`** in the navigation bar to step through visited topics.
- **Cross-References & External Links**: Internal `moduslot-help://<topic_id>` and relative `.md` links navigate inside the browser; `http://` and `https://` links open in your system web browser.

## Safe Dirty-State Prompting

Switching modules in the sidebar never triggers destructive prompts. Unsaved-change prompts (**Save**, **Discard**, **Cancel**) are triggered only when:

1. Closing a document or exiting the ModuSlot application window (`Ctrl+Q` / window close).
2. Disabling an enabled module (or a dependency of a dirty module) in **Preferences → Installed Modules**. Selecting **Cancel** safely aborts the deactivation and reverts the checkbox.
