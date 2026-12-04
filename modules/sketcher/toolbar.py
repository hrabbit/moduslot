"""Toolbar actions and viewport controls for the Sketcher module."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QButtonGroup, QComboBox, QHBoxLayout, QToolButton, QWidget

from moduslot.ui.icons import get_icon_manager


class SketcherToolbarControls:
    """Owns all Sketcher toolbar widgets, dropdowns, tool actions, and clear actions."""

    def __init__(self, parent: QWidget) -> None:
        icons = get_icon_manager()

        # Brand, Track System, and Space Dropdowns
        self.brand_combo = QComboBox(parent)
        self.brand_combo.setObjectName("combo_sketcher_brand")
        self.brand_combo.setToolTip("Select Track Brand")
        self.brand_combo.setMinimumWidth(130)

        self.system_combo = QComboBox(parent)
        self.system_combo.setObjectName("combo_sketcher_system")
        self.system_combo.setToolTip("Select Track System")
        self.system_combo.setMinimumWidth(165)

        self.space_combo = QComboBox(parent)
        self.space_combo.setObjectName("combo_sketcher_space")
        self.space_combo.setToolTip("Select Space Diagram (table/room boundary)")
        self.space_combo.setMinimumWidth(185)

        # Tool Group: Pen (P), Eraser (E), Pan (V)
        self.tool_group = QActionGroup(parent)
        self.tool_group.setExclusive(True)

        self.action_pen = QAction(icons.get_icon("tool_draw"), "Pen (P)", parent)
        self.action_pen.setProperty("sf_icon_name", "tool_draw")
        self.action_pen.setCheckable(True)
        self.action_pen.setChecked(True)
        self.action_pen.setShortcut(QKeySequence("P"))
        self.action_pen.setToolTip("Freehand draw track strokes (P)")
        self.tool_group.addAction(self.action_pen)

        self.action_eraser = QAction(icons.get_icon("delete"), "Eraser (E)", parent)
        self.action_eraser.setProperty("sf_icon_name", "delete")
        self.action_eraser.setCheckable(True)
        self.action_eraser.setShortcut(QKeySequence("E"))
        self.action_eraser.setToolTip("Trim or erase stroke segments (E)")
        self.tool_group.addAction(self.action_eraser)

        self.action_pan = QAction(icons.get_icon("tool_select"), "Pan (V)", parent)
        self.action_pan.setProperty("sf_icon_name", "tool_select")
        self.action_pan.setCheckable(True)
        self.action_pan.setShortcut(QKeySequence("V"))
        self.action_pan.setToolTip("Pan viewport (V)")
        self.tool_group.addAction(self.action_pan)

        # Advisory Curvature Validation Action: [ 🔍 Check Turn Radii ]
        self.action_check_radii = QAction(icons.get_icon("search"), "Check Turn Radii", parent)
        self.action_check_radii.setProperty("sf_icon_name", "search")
        self.action_check_radii.setToolTip(
            "Inspect drawn turns against active track system minimum curve radius"
        )

        # Grid Toggle Action: [ ⊞ Grid ]
        self.action_grid = QAction(icons.get_icon("view_2d"), "Grid", parent)
        self.action_grid.setProperty("sf_icon_name", "view_2d")
        self.action_grid.setCheckable(True)
        self.action_grid.setChecked(True)
        self.action_grid.setToolTip("Toggle background measurement grid")

        # Grouped Viewport Controls: Icon-Only [ ⌖ Center | ⤢ Zoom to Fit ]
        self.viewport_group_widget = QWidget(parent)
        self.viewport_group_widget.setObjectName("SketcherViewportNavGroup")
        vp_layout = QHBoxLayout(self.viewport_group_widget)
        vp_layout.setContentsMargins(0, 0, 0, 0)
        vp_layout.setSpacing(2)

        self.viewport_btn_group = QButtonGroup(self.viewport_group_widget)
        self.viewport_btn_group.setExclusive(False)

        self.btn_center = QToolButton(self.viewport_group_widget)
        self.btn_center.setObjectName("btn_sketcher_center")
        self.btn_center.setText("Center")
        self.btn_center.setIcon(icons.get_icon("search"))
        self.btn_center.setProperty("sf_icon_name", "search")
        self.btn_center.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_center.setToolTip("Center viewport on scene origin (0, 0)")
        self.btn_center.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_zoom_fit = QToolButton(self.viewport_group_widget)
        self.btn_zoom_fit.setObjectName("btn_sketcher_zoom_fit")
        self.btn_zoom_fit.setText("Zoom to Fit")
        self.btn_zoom_fit.setIcon(icons.get_icon("zoom_fit"))
        self.btn_zoom_fit.setProperty("sf_icon_name", "zoom_fit")
        self.btn_zoom_fit.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.btn_zoom_fit.setToolTip("Frame space boundary and drawn strokes")
        self.btn_zoom_fit.setCursor(Qt.CursorShape.PointingHandCursor)

        self.viewport_btn_group.addButton(self.btn_center)
        self.viewport_btn_group.addButton(self.btn_zoom_fit)
        vp_layout.addWidget(self.btn_center)
        vp_layout.addWidget(self.btn_zoom_fit)

        # Clear Actions: Clear Lines vs Clear Track
        self.action_clear_lines = QAction(icons.get_icon("delete"), "Clear Lines", parent)
        self.action_clear_lines.setProperty("sf_icon_name", "delete")
        self.action_clear_lines.setToolTip("Clear drawn sketch strokes (keeps generated track)")

        self.action_clear_track = QAction(icons.get_icon("close"), "Clear Track", parent)
        self.action_clear_track.setProperty("sf_icon_name", "close")
        self.action_clear_track.setEnabled(False)
        self.action_clear_track.setToolTip("Clear generated modular track and BOM (keeps lines)")

        # File Menu Actions
        self.action_new_sketch = QAction(icons.get_icon("file_new"), "New Sketch", parent)
        self.action_new_sketch.setShortcut(QKeySequence.StandardKey.New)

        self.action_open_sketch = QAction(icons.get_icon("file_open"), "Open Sketch...", parent)
        self.action_open_sketch.setShortcut(QKeySequence.StandardKey.Open)

        self.action_save_sketch = QAction(icons.get_icon("file_save"), "Save", parent)
        self.action_save_sketch.setShortcut(QKeySequence.StandardKey.Save)

        self.action_save_sketch_as = QAction(icons.get_icon("file_save"), "Save As...", parent)
        self.action_save_sketch_as.setShortcut(QKeySequence("Ctrl+Shift+S"))

    def set_drawing_tools_enabled(self, enabled: bool) -> None:
        """Enable or disable Pen and Eraser actions based on the Space-first gate."""
        self.action_pen.setEnabled(bool(enabled))
        self.action_eraser.setEnabled(bool(enabled))

    def set_has_generated_track(self, has_track: bool) -> None:
        """Enable ``Clear Track`` strictly when a generated track is present."""
        self.action_clear_track.setEnabled(bool(has_track))
