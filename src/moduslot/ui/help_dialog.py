"""Modeless, searchable, theme-aware Help Browser dialog for ModuSlot."""

from __future__ import annotations

from typing import TYPE_CHECKING

import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QTextCursor, QTextImageFormat
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from moduslot.core.help import HelpRegistry, HelpTopic, get_help_registry
from moduslot.core.theme import ThemeManager, get_theme_manager
from moduslot.services.event_bus import EventBus, get_event_bus
from moduslot.ui.icons import IconManager

if TYPE_CHECKING:
    from moduslot.modules.loader import ModuleManager

_ROLE_TOPIC_ID = Qt.ItemDataRole.UserRole
_TREE_ICON_SIZE = QSize(16, 16)
_SEARCH_DEBOUNCE_MS = 120


class HelpDialog(QDialog):
    """Unified, modeless Help Browser for core workbench and module documentation."""

    def __init__(
        self,
        help_registry: HelpRegistry | None = None,
        module_manager: ModuleManager | None = None,
        theme_manager: ThemeManager | None = None,
        icon_manager: IconManager | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ModuSlotHelpDialog")
        self.setWindowTitle("ModuSlot Help")
        self.setModal(False)
        self.resize(920, 620)
        self.setMinimumSize(680, 440)

        self._help_registry = help_registry if help_registry is not None else get_help_registry()
        self._module_manager = module_manager
        self._theme_manager = theme_manager if theme_manager is not None else get_theme_manager()
        self._icon_manager = (
            icon_manager
            if icon_manager is not None
            else IconManager(theme_manager=self._theme_manager)
        )
        self._event_bus = event_bus if event_bus is not None else get_event_bus()

        self._history: list[str] = []
        self._history_index: int = -1
        self._current_topic_id: str | None = None
        self._topic_items: dict[str, QTreeWidgetItem] = {}

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(_SEARCH_DEBOUNCE_MS)
        self._search_timer.timeout.connect(self.apply_search_filter)

        self._build_ui()
        self.apply_theme_styling()
        self._event_bus.preferences_updated.connect(self._on_preferences_updated)
        self.refresh_tree()

    def _build_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)
        root_layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)

        # Left navigation sidebar
        sidebar = QWidget(splitter)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(6)

        self.search_input = QLineEdit(sidebar)
        self.search_input.setObjectName("help_search_input")
        self.search_input.setPlaceholderText("Search help topics...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search_text_changed)
        self.search_input.returnPressed.connect(self.apply_search_filter)
        sidebar_layout.addWidget(self.search_input)

        self.topic_tree = QTreeWidget(sidebar)
        self.topic_tree.setObjectName("help_topic_tree")
        self.topic_tree.setHeaderHidden(True)
        self.topic_tree.setIconSize(_TREE_ICON_SIZE)
        self.topic_tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        sidebar_layout.addWidget(self.topic_tree, stretch=1)

        # Right content pane
        content_pane = QWidget(splitter)
        content_layout = QVBoxLayout(content_pane)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(6)

        nav_bar = QHBoxLayout()
        nav_bar.setContentsMargins(0, 0, 0, 0)
        nav_bar.setSpacing(6)

        self.back_btn = QPushButton("← Back", content_pane)
        self.back_btn.setObjectName("help_back_btn")
        self.back_btn.setEnabled(False)
        self.back_btn.clicked.connect(self.go_back)
        nav_bar.addWidget(self.back_btn)

        self.forward_btn = QPushButton("Forward →", content_pane)
        self.forward_btn.setObjectName("help_forward_btn")
        self.forward_btn.setEnabled(False)
        self.forward_btn.clicked.connect(self.go_forward)
        nav_bar.addWidget(self.forward_btn)

        self.breadcrumb_label = QLabel("ModuSlot Help", content_pane)
        self.breadcrumb_label.setObjectName("help_breadcrumb_label")
        nav_bar.addWidget(self.breadcrumb_label, stretch=1)
        content_layout.addLayout(nav_bar)

        self.content_browser = QTextBrowser(content_pane)
        self.content_browser.setObjectName("help_content_browser")
        self.content_browser.setOpenLinks(False)
        self.content_browser.anchorClicked.connect(self._on_anchor_clicked)
        content_layout.addWidget(self.content_browser, stretch=1)

        splitter.addWidget(sidebar)
        splitter.addWidget(content_pane)
        splitter.setSizes([260, 640])
        root_layout.addWidget(splitter, stretch=1)

    @property
    def current_topic_id(self) -> str | None:
        """Return the ID of the currently displayed help topic, if any."""
        return self._current_topic_id

    def _on_preferences_updated(self, _payload: dict[str, object]) -> None:
        if not shiboken6.isValid(self):
            return
        self.apply_theme_styling()
        self.refresh_tree()

    def apply_theme_styling(self) -> None:
        """Apply theme-aware Markdown CSS styling using active ``ThemeManager`` tokens."""
        bg_canvas = self._theme_manager.get_color_token("bg-canvas")
        bg_surface = self._theme_manager.get_color_token("bg-surface")
        bg_card = self._theme_manager.get_color_token("bg-card")
        border = self._theme_manager.get_color_token("border-default")
        text_primary = self._theme_manager.get_color_token("text-primary")
        text_secondary = self._theme_manager.get_color_token("text-secondary")
        accent = self._theme_manager.get_color_token("accent-primary")

        doc_css = (
            f"body {{ color: {text_primary}; background-color: {bg_canvas}; line-height: 1.5; }}"
            f"h1, h2, h3 {{ color: {text_primary}; }}"
            f"a {{ color: {accent}; text-decoration: none; }}"
            f"code, pre {{ background-color: {bg_card}; color: {text_primary}; "
            f"font-family: monospace; padding: 2px 4px; }}"
            f"blockquote {{ color: {text_secondary}; border-left: 3px solid {accent}; "
            f"padding-left: 10px; margin-left: 0; }}"
            f"table {{ border-collapse: collapse; margin: 8px 0; }}"
            f"th, td {{ border: 1px solid {border}; padding: 4px 8px; }}"
            f"th {{ background-color: {bg_surface}; }}"
        )
        self.content_browser.document().setDefaultStyleSheet(doc_css)
        self.content_browser.setStyleSheet(
            f"QTextBrowser#help_content_browser {{ background-color: {bg_canvas}; "
            f"color: {text_primary}; border: 1px solid {border}; padding: 12px; }}"
        )
        if self._current_topic_id is not None:
            topic = self._help_registry.get_topic(self._current_topic_id)
            if topic is not None:
                self.content_browser.setMarkdown(topic.load_markdown())

    def _on_search_text_changed(self, _text: str) -> None:
        self._search_timer.start()

    def apply_search_filter(self) -> None:
        """Filter the sidebar tree using the current search input text."""
        self._search_timer.stop()
        query = self.search_input.text().strip()
        if not query:
            self.refresh_tree()
            return

        self.topic_tree.blockSignals(True)
        self.topic_tree.clear()
        self._topic_items.clear()

        results = self._help_registry.search(query)
        if not results:
            empty_item = QTreeWidgetItem(["No matching help topics"])
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.topic_tree.addTopLevelItem(empty_item)
        else:
            for hit in results:
                item = QTreeWidgetItem([f"{hit.topic.title} — {hit.section_label}"])
                item.setData(0, _ROLE_TOPIC_ID, hit.topic.id)
                if hit.snippet:
                    item.setToolTip(0, hit.snippet)
                self.topic_tree.addTopLevelItem(item)
                self._topic_items[hit.topic.id] = item

        self.topic_tree.blockSignals(False)

    def _populate_topic_branch(
        self,
        parent_item: QTreeWidgetItem,
        topics: list[HelpTopic],
    ) -> None:
        """Add ``topics`` under ``parent_item``, preserving nested ``parent_id`` hierarchy."""
        created: dict[str, QTreeWidgetItem] = {}
        pending = list(topics)
        while pending:
            progressed = False
            remaining: list[HelpTopic] = []
            for topic in pending:
                if topic.parent_id and topic.parent_id in created:
                    container = created[topic.parent_id]
                elif topic.parent_id and any(t.id == topic.parent_id for t in topics):
                    remaining.append(topic)
                    continue
                else:
                    container = parent_item
                item = QTreeWidgetItem([topic.title])
                item.setData(0, _ROLE_TOPIC_ID, topic.id)
                container.addChild(item)
                created[topic.id] = item
                self._topic_items[topic.id] = item
                progressed = True
            if not progressed:
                for topic in remaining:
                    item = QTreeWidgetItem([topic.title])
                    item.setData(0, _ROLE_TOPIC_ID, topic.id)
                    parent_item.addChild(item)
                    created[topic.id] = item
                    self._topic_items[topic.id] = item
                break
            pending = remaining

    def refresh_tree(self) -> None:
        """Rebuild the navigation tree from the current ``HelpRegistry`` state."""
        self.topic_tree.blockSignals(True)
        self.topic_tree.clear()
        self._topic_items.clear()

        core_topics = self._help_registry.get_core_topics()
        core_root = QTreeWidgetItem(["ModuSlot Workbench"])
        core_root.setFlags(Qt.ItemFlag.ItemIsEnabled)
        core_root.setIcon(
            0,
            self._icon_manager.get_icon(
                "documentation",
                color_token="text-primary",
                size=_TREE_ICON_SIZE,
            ),
        )
        self._populate_topic_branch(core_root, core_topics)
        self.topic_tree.addTopLevelItem(core_root)
        core_root.setExpanded(True)

        sections = self._help_registry.get_module_sections()
        if sections:
            modules_root = QTreeWidgetItem(["Modules"])
            modules_root.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for section in sections:
                mod_item = QTreeWidgetItem([section.module_name])
                mod_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                mod_item.setIcon(
                    0,
                    self._icon_manager.get_icon(
                        section.icon or "puzzle",
                        color_token="text-primary",
                        size=_TREE_ICON_SIZE,
                    ),
                )
                self._populate_topic_branch(mod_item, list(section.topics))
                modules_root.addChild(mod_item)
                mod_item.setExpanded(True)
            self.topic_tree.addTopLevelItem(modules_root)
            modules_root.setExpanded(True)

        if self._current_topic_id and self._current_topic_id in self._topic_items:
            self.topic_tree.setCurrentItem(self._topic_items[self._current_topic_id])

        self.topic_tree.blockSignals(False)

    def _update_history_buttons(self) -> None:
        self.back_btn.setEnabled(self._history_index > 0)
        self.forward_btn.setEnabled(
            self._history_index >= 0 and self._history_index < len(self._history) - 1
        )

    def _on_tree_selection_changed(self) -> None:
        selected = self.topic_tree.selectedItems()
        if not selected:
            return
        topic_id = selected[0].data(0, _ROLE_TOPIC_ID)
        if isinstance(topic_id, str) and topic_id:
            self.navigate_to_topic(topic_id, push_history=True)

    def navigate_to_topic(self, topic_id: str, *, push_history: bool = True) -> bool:
        """Render ``topic_id`` in the content browser and update history/breadcrumb."""
        topic = self._help_registry.get_topic(topic_id)
        if topic is None:
            return False

        self._current_topic_id = topic.id
        section_label = self._help_registry.get_section_label(topic)
        self.breadcrumb_label.setText(f"{section_label} > {topic.title}")
        if topic.content_path is not None:
            base_dir = topic.content_path.parent.resolve()
            self.content_browser.setSearchPaths([str(base_dir)])
            self.content_browser.document().setBaseUrl(QUrl.fromLocalFile(f"{base_dir}/"))
        else:
            self.content_browser.setSearchPaths([])
            self.content_browser.document().setBaseUrl(QUrl())
        self.content_browser.setMarkdown(topic.load_markdown())
        self._constrain_document_images(
            topic.content_path.parent.resolve() if topic.content_path is not None else None
        )

        if push_history and (
            self._history_index < 0 or self._history[self._history_index] != topic.id
        ):
            self._history = self._history[: self._history_index + 1]
            self._history.append(topic.id)
            self._history_index = len(self._history) - 1
        self._update_history_buttons()

        if topic.id in self._topic_items:
            self.topic_tree.blockSignals(True)
            self.topic_tree.setCurrentItem(self._topic_items[topic.id])
            self.topic_tree.blockSignals(False)
        return True

    def _constrain_document_images(self, base_dir: object | None) -> None:
        """Clamp rendered help images to viewport width, degrading gracefully on missing files."""
        doc = self.content_browser.document()
        max_width = max(360, self.content_browser.viewport().width() - 36)
        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.isValid():
                    char_fmt = fragment.charFormat()
                    if char_fmt.isImageFormat():
                        img_fmt = char_fmt.toImageFormat()
                        img_name = img_fmt.name().strip()
                        if img_name and base_dir is not None:
                            from pathlib import Path

                            img_path = Path(str(base_dir)) / img_name
                            if img_path.is_file():
                                qimg = QImage(str(img_path))
                                if not qimg.isNull() and qimg.width() > max_width:
                                    scale = max_width / float(qimg.width())
                                    new_fmt = QTextImageFormat(img_fmt)
                                    new_fmt.setWidth(float(max_width))
                                    new_fmt.setHeight(float(qimg.height()) * scale)
                                    cursor = QTextCursor(doc)
                                    cursor.setPosition(fragment.position())
                                    cursor.setPosition(
                                        fragment.position() + fragment.length(),
                                        QTextCursor.MoveMode.KeepAnchor,
                                    )
                                    cursor.setCharFormat(new_fmt)
                it += 1
            block = block.next()

    def open_topic(self, topic_id: str) -> None:
        """Open the Help Browser directly to ``topic_id`` (with graceful fallback)."""
        self.open_help(topic_id=topic_id)

    def go_back(self) -> bool:
        """Navigate to the previous topic in history."""
        if self._history_index <= 0:
            return False
        self._history_index -= 1
        return self.navigate_to_topic(self._history[self._history_index], push_history=False)

    def go_forward(self) -> bool:
        """Navigate to the next topic in history."""
        if self._history_index < 0 or self._history_index >= len(self._history) - 1:
            return False
        self._history_index += 1
        return self.navigate_to_topic(self._history[self._history_index], push_history=False)

    def _on_anchor_clicked(self, url: QUrl) -> None:
        scheme = url.scheme().lower()
        if scheme == "moduslot-help":
            raw_target = f"{url.host()}{url.path()}".strip("/")
            if raw_target:
                self.navigate_to_topic(raw_target, push_history=True)
            return
        if scheme in {"http", "https"}:
            QDesktopServices.openUrl(url)
            return

        href = url.toString().strip()
        if href and self._current_topic_id is not None:
            current = self._help_registry.get_topic(self._current_topic_id)
            if current is not None:
                resolved = self._help_registry.resolve_relative_topic(current, href)
                if resolved is not None:
                    self.navigate_to_topic(resolved.id, push_history=True)

    def _resolve_initial_topic_id(
        self,
        topic_id: str | None,
        active_module_id: str | None,
    ) -> str | None:
        if topic_id:
            cleaned_topic = topic_id.split("#", 1)[0].strip()
            if cleaned_topic and self._help_registry.get_topic(cleaned_topic) is not None:
                return cleaned_topic
            if "." in cleaned_topic:
                prefix_module = cleaned_topic.split(".", 1)[0]
                fallback_mod_topic = self._help_registry.get_default_topic_for_module(prefix_module)
                if fallback_mod_topic is not None:
                    return fallback_mod_topic.id

        if active_module_id:
            if self._module_manager is not None:
                module = self._module_manager.get_module(active_module_id)
                if module is not None:
                    get_active_id = getattr(module, "get_active_help_topic_id", None)
                    if callable(get_active_id):
                        candidate = get_active_id()
                        if (
                            isinstance(candidate, str)
                            and self._help_registry.get_topic(candidate) is not None
                        ):
                            return candidate
            default_mod_topic = self._help_registry.get_default_topic_for_module(active_module_id)
            if default_mod_topic is not None:
                return default_mod_topic.id

        core_topics = self._help_registry.get_core_topics()
        return core_topics[0].id if core_topics else None

    def open_help(
        self,
        topic_id: str | None = None,
        active_module_id: str | None = None,
    ) -> None:
        """Refresh topics, select the contextual topic, and show the Help Browser."""
        if self.search_input.text():
            self.search_input.blockSignals(True)
            self.search_input.clear()
            self.search_input.blockSignals(False)
        self.refresh_tree()

        target_id = self._resolve_initial_topic_id(topic_id, active_module_id)
        if target_id is not None:
            self.navigate_to_topic(target_id, push_history=True)
        else:
            self.breadcrumb_label.setText("ModuSlot Help")
            self.content_browser.setMarkdown(
                "# ModuSlot Help\n\nNo help topics are currently registered."
            )

        self.show()
        self.raise_()
        self.activateWindow()
