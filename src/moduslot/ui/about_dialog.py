"""Theme-aware About ModuSlot dialog displaying GPLv3 Appropriate Legal Notices."""

from __future__ import annotations

import importlib.metadata
import re
from pathlib import Path

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from moduslot import __version__ as _fallback_version
from moduslot.core.i18n import I18nManager, get_i18n
from moduslot.core.theme import ThemeManager, get_theme_manager

GPL_V3_URL = "https://www.gnu.org/licenses/gpl-3.0.html"
DEFAULT_COPYRIGHT_LINE = "Copyright (C) 2026 Scott"

_PLACEHOLDER_RE = re.compile(r"\s*\(Replace[^)]*\)\s*$", re.IGNORECASE)


def get_app_version() -> str:
    """Return the installed ``moduslot`` package version with editable-checkout fallback."""
    try:
        return importlib.metadata.version("moduslot")
    except importlib.metadata.PackageNotFoundError:
        return _fallback_version


def _find_repo_file(filename: str) -> Path | None:
    """Locate a root licensing file relative to the package source tree or CWD."""
    candidates = [
        Path(__file__).resolve().parents[3] / filename,
        Path.cwd() / filename,
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _read_text_file(filename: str, fallback: str) -> str:
    path = _find_repo_file(filename)
    if path is None:
        return fallback
    try:
        return path.read_text(encoding="utf-8").strip() or fallback
    except OSError:
        return fallback


def load_copyright_line() -> str:
    """Read the primary copyright line from ``COPYRIGHT`` with clean fallback."""
    path = _find_repo_file("COPYRIGHT")
    if path is not None:
        try:
            for raw_line in path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if line.lower().startswith("copyright"):
                    cleaned = _PLACEHOLDER_RE.sub("", line).strip()
                    if cleaned:
                        return cleaned
        except OSError:
            pass
    return DEFAULT_COPYRIGHT_LINE


def build_legal_notice_text(
    version: str | None = None,
    copyright_line: str | None = None,
) -> str:
    """Build the GPLv3 Sections 5(d) & 7(b) Appropriate Legal Notices text block."""
    resolved_version = version or get_app_version()
    resolved_copyright = copyright_line or load_copyright_line()
    return (
        f"ModuSlot v{resolved_version}\n"
        "Modular Desktop Slot Car Suite\n"
        f"{resolved_copyright}\n\n"
        "This program comes with ABSOLUTELY NO WARRANTY.\n"
        "You may redistribute and/or modify this work under the terms of the\n"
        "GNU General Public License, version 3 or (at your option) any later version.\n\n"
        "View the full license in the LICENSE file included with this application\n"
        f"or at {GPL_V3_URL}."
    )


class AboutDialog(QDialog):
    """Modal About dialog displaying version, GPLv3 legal notices, and license viewer."""

    def __init__(
        self,
        *,
        theme_manager: ThemeManager | None = None,
        i18n: I18nManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme_manager = theme_manager or get_theme_manager()
        self._i18n = i18n or get_i18n()
        self._version = get_app_version()
        self._copyright_line = load_copyright_line()
        self._legal_notice_text = build_legal_notice_text(
            version=self._version,
            copyright_line=self._copyright_line,
        )

        self.setObjectName("AboutDialog")
        self.setModal(True)
        self.setWindowTitle(self._i18n.t("about.title", default="About ModuSlot"))
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        self.title_label = QLabel(f"ModuSlot v{self._version}", self)
        self.title_label.setObjectName("AboutTitleLabel")
        layout.addWidget(self.title_label)

        self.subtitle_label = QLabel(
            self._i18n.t("about.subtitle", default="Modular Desktop Slot Car Suite"),
            self,
        )
        self.subtitle_label.setObjectName("AboutSubtitleLabel")
        layout.addWidget(self.subtitle_label)

        self.legal_notice_label = QLabel(self._legal_notice_text, self)
        self.legal_notice_label.setObjectName("AboutLegalNoticeLabel")
        self.legal_notice_label.setWordWrap(True)
        self.legal_notice_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        layout.addWidget(self.legal_notice_label)

        self.license_link_label = QLabel(
            f'<a href="{GPL_V3_URL}">{GPL_V3_URL}</a>',
            self,
        )
        self.license_link_label.setObjectName("AboutLicenseLinkLabel")
        self.license_link_label.setOpenExternalLinks(True)
        layout.addWidget(self.license_link_label)

        # Collapsible license & module-exception viewer
        self.license_tabs = QTabWidget(self)
        self.license_tabs.setObjectName("AboutLicenseTabs")

        self.license_viewer = QPlainTextEdit(self)
        self.license_viewer.setObjectName("AboutLicenseViewer")
        self.license_viewer.setReadOnly(True)
        self.license_viewer.setMinimumHeight(200)
        self.license_viewer.setPlainText(
            _read_text_file(
                "LICENSE",
                "GNU General Public License v3.0 — see https://www.gnu.org/licenses/gpl-3.0.html",
            )
        )
        self.license_tabs.addTab(self.license_viewer, "LICENSE (GPLv3)")

        self.exception_viewer = QPlainTextEdit(self)
        self.exception_viewer.setObjectName("AboutExceptionViewer")
        self.exception_viewer.setReadOnly(True)
        self.exception_viewer.setMinimumHeight(200)
        self.exception_viewer.setPlainText(
            _read_text_file(
                "LICENSE-EXCEPTION",
                "ModuSlot Module Interface Exception (GPLv3 Section 7 Additional Permission).",
            )
        )
        self.license_tabs.addTab(self.exception_viewer, "LICENSE-EXCEPTION")

        self.license_tabs.setVisible(False)
        layout.addWidget(self.license_tabs)

        btn_row = QHBoxLayout()
        self.btn_toggle_license = QPushButton(
            self._i18n.t("about.show_license", default="Show License & Exception"),
            self,
        )
        self.btn_toggle_license.setObjectName("btn_about_toggle_license")
        self.btn_toggle_license.clicked.connect(self._on_toggle_license)

        self.btn_close = QPushButton(
            self._i18n.t("common.close", default="Close"),
            self,
        )
        self.btn_close.setObjectName("btn_about_close")
        self.btn_close.setDefault(True)
        self.btn_close.clicked.connect(self.accept)

        btn_row.addWidget(self.btn_toggle_license)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        layout.addLayout(btn_row)

        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self._apply_theme()

    @property
    def legal_notice_text(self) -> str:
        """Return the formatted GPLv3 Appropriate Legal Notices text."""
        return self._legal_notice_text

    def _on_toggle_license(self) -> None:
        show = not self.license_tabs.isVisible()
        self.license_tabs.setVisible(show)
        if show:
            self.btn_toggle_license.setText(
                self._i18n.t("about.hide_license", default="Hide License & Exception")
            )
        else:
            self.btn_toggle_license.setText(
                self._i18n.t("about.show_license", default="Show License & Exception")
            )
        self.adjustSize()

    def _on_theme_changed(self, _style_name: str = "", _color_mode: str = "") -> None:
        if not shiboken6.isValid(self):
            return
        self._apply_theme()

    def _apply_theme(self) -> None:
        tokens = self._theme_manager.get_tokens()
        surface = tokens["bg_surface"]
        card = tokens["bg_card"]
        border = tokens["border_input"]
        text_primary = tokens["text_primary"]
        text_secondary = tokens["text_secondary"]
        accent = tokens["accent_electric"]
        self.setStyleSheet(
            f"QDialog#AboutDialog {{ background-color: {surface}; color: {text_primary}; }}"
            f"QLabel#AboutTitleLabel {{ font-size: 18px; font-weight: 700;"
            f" color: {text_primary}; }}"
            f"QLabel#AboutSubtitleLabel {{ font-size: 13px; color: {text_secondary}; }}"
            f"QLabel#AboutLegalNoticeLabel {{ background-color: {card}; border: 1px solid {border};"
            f" border-radius: 6px; padding: 12px; color: {text_primary}; }}"
            f"QLabel#AboutLicenseLinkLabel {{ color: {accent}; }}"
        )
