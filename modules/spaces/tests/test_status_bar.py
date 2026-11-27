"""Unit and integration tests for Spaces status bar area indicator and window title sync."""

from __future__ import annotations

from pathlib import Path

from pytestqt.qtbot import QtBot

from modules.spaces.commands import AddHandleCommand, AddSegmentCommand, DeleteSegmentCommand
from modules.spaces.engine import SpacesEngine
from modules.spaces.geometry import Point2D
from modules.spaces.models import SpaceDocument
from modules.spaces.module import SpacesModule
from modules.spaces.view import SpacesView
from modules.spaces.widgets.status_area_badge import SpacesAreaStatusWidget, format_area
from slotforge.core.config import ConfigManager
from slotforge.core.theme import ThemeManager
from slotforge.modules.base import ModuleMetadata
from slotforge.modules.loader import ModuleManager
from slotforge.services.db import DatabaseManager
from slotforge.services.event_bus import EventBus
from slotforge.services.mqtt_service import MqttService
from slotforge.ui.main_window import MainWindow


def _add_rectangle(
    doc: SpaceDocument,
    x0: float,
    y0: float,
    width: float,
    height: float,
) -> tuple[list[str], list[str]]:
    """Add a closed axis-aligned rectangle to ``doc`` and return ``(handle_ids, segment_ids)``."""
    h1 = doc.add_handle(Point2D(x0, y0))
    h2 = doc.add_handle(Point2D(x0 + width, y0))
    h3 = doc.add_handle(Point2D(x0 + width, y0 + height))
    h4 = doc.add_handle(Point2D(x0, y0 + height))
    s1 = doc.add_segment(h1.id, h2.id)
    s2 = doc.add_segment(h2.id, h3.id)
    s3 = doc.add_segment(h3.id, h4.id)
    s4 = doc.add_segment(h4.id, h1.id)
    return [h1.id, h2.id, h3.id, h4.id], [s1.id, s2.id, s3.id, s4.id]


def test_format_area_metric_and_imperial() -> None:
    """format_area formats m², mm², sq ft, and sq in accurately."""
    # Metric >= 1 m² -> m²
    assert format_area(14_250_000.0, "metric") == "14.25 m²"
    assert format_area(1_000_000.0, "metric") == "1.00 m²"
    # Metric < 1 m² -> mm²
    assert format_area(500_000.0, "metric") == "500000 mm²"

    # Imperial >= 144 sq in (1 sq ft = 92,903.04 mm²) -> sq ft
    assert format_area(92_903.04 * 10.0, "imperial") == "10.00 sq ft"
    # Imperial < 144 sq in -> sq in
    assert format_area(645.16 * 50.0, "imperial") == "50.0 sq in"


def test_area_status_widget_unit_formatting_and_warning_states(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SpacesAreaStatusWidget formats Metric/Imperial areas and warning/invalid states."""
    cfg = ConfigManager(config_path=isolated_runtime_root / "config.json")
    cfg.set("general", "units", "metric")
    cfg.save_config(cfg.get_all())

    bus = EventBus()
    theme = ThemeManager()
    widget = SpacesAreaStatusWidget(config_manager=cfg, theme_manager=theme, event_bus=bus)
    qtbot.addWidget(widget)

    # Initial incomplete state
    assert widget.is_valid is False
    assert "Incomplete Space" in widget.text

    # Metric large area (m²)
    widget.update_status(is_valid=True, net_area_mm2=14_250_000.0)
    assert widget.is_valid is True
    assert widget.text == "Area: 14.25 m²"

    # Metric small tabletop area (mm²)
    widget.update_status(is_valid=True, net_area_mm2=250_000.0)
    assert widget.text == "Area: 250000 mm²"

    # Switch to Imperial via ConfigManager + EventBus.units_changed
    cfg.set("general", "unit_system", "imperial")
    widget.update_status(is_valid=True, net_area_mm2=14_250_000.0)
    expected_sqft = (14_250_000.0 / 645.16) / 144.0
    assert widget.text == f"Area: {expected_sqft:.2f} sq ft"

    # Live reactivity when units_changed emits
    cfg.set("general", "unit_system", "metric")
    bus.units_changed.emit("metric")
    assert widget.text == "Area: 14.25 m²"

    # Live reactivity on preferences_updated and theme_changed
    cfg.set("general", "unit_system", "imperial")
    bus.preferences_updated.emit(cfg.get_all())
    assert widget.text == f"Area: {expected_sqft:.2f} sq ft"
    theme.theme_changed.emit("Modern", "Dark")

    # Self-intersecting / invalid boundary state
    widget.update_status(is_valid=False, net_area_mm2=0.0, error_reason="invalid_boundary")
    assert widget.is_valid is False
    assert "Invalid Boundary" in widget.text

    # Custom error reason fallback
    widget.update_status(is_valid=False, net_area_mm2=0.0, error_reason="Degenerate polygon")
    assert "Degenerate polygon" in widget.text


def test_spaces_view_area_status_open_valid_hole_and_self_intersecting(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SpacesView calculates exact area for closed loops, hole cutouts, and invalid shapes."""
    cfg = ConfigManager(config_path=isolated_runtime_root / "config.json")
    cfg.set("general", "units", "metric")
    cfg.save_config(cfg.get_all())

    bus = EventBus()
    engine = SpacesEngine(config_manager=cfg)
    view = SpacesView(engine=engine, event_bus=bus)
    qtbot.addWidget(view)

    # Blank canvas -> Incomplete Space
    assert view.area_status_widget.is_valid is False
    assert "Incomplete Space" in view.area_status_widget.text

    # Open 2-segment chain -> Incomplete Space
    view.undo_stack.push(
        AddHandleCommand(
            view.document,
            Point2D(0.0, 0.0),
            handle_id="h1",
            on_changed=view._on_canvas_refresh,
        )
    )
    view.undo_stack.push(
        AddHandleCommand(
            view.document,
            Point2D(4000.0, 0.0),
            handle_id="h2",
            on_changed=view._on_canvas_refresh,
        )
    )
    view.undo_stack.push(
        AddSegmentCommand(
            view.document,
            "h1",
            "h2",
            on_changed=view._on_canvas_refresh,
        )
    )
    assert view.area_status_widget.is_valid is False
    assert "Incomplete Space" in view.area_status_widget.text

    # Valid closed 4000mm x 3000mm rectangle -> 12.00 m²
    view.new_space()
    _handles, segs = _add_rectangle(view.document, 0.0, 0.0, 4000.0, 3000.0)
    view.update_area_status()
    assert view.area_status_widget.is_valid is True
    assert abs(view.area_status_widget.net_area_mm2 - 12_000_000.0) < 1e-3
    assert view.area_status_widget.text == "Area: 12.00 m²"

    # Add inner 1000mm x 2000mm cutout hole -> net area = 12.00 - 2.00 = 10.00 m²
    _add_rectangle(view.document, 500.0, 500.0, 1000.0, 2000.0)
    view.update_area_status()
    assert view.area_status_widget.is_valid is True
    assert abs(view.area_status_widget.net_area_mm2 - 10_000_000.0) < 1e-3
    assert view.area_status_widget.text == "Area: 10.00 m²"

    # Deleting a segment opens the outer loop -> Incomplete Space; Undo restores 10.00 m²
    view.undo_stack.push(
        DeleteSegmentCommand(view.document, segs[0], on_changed=view._on_canvas_refresh)
    )
    assert view.area_status_widget.is_valid is False
    assert "Incomplete Space" in view.area_status_widget.text

    view.undo_stack.undo()
    assert view.area_status_widget.is_valid is True
    assert view.area_status_widget.text == "Area: 10.00 m²"

    # Self-intersecting bowtie polygon -> Invalid Boundary
    view.new_space()
    bh1 = view.document.add_handle(Point2D(0.0, 0.0))
    bh2 = view.document.add_handle(Point2D(2000.0, 2000.0))
    bh3 = view.document.add_handle(Point2D(2000.0, 0.0))
    bh4 = view.document.add_handle(Point2D(0.0, 2000.0))
    view.document.add_segment(bh1.id, bh2.id)
    view.document.add_segment(bh2.id, bh3.id)
    view.document.add_segment(bh3.id, bh4.id)
    view.document.add_segment(bh4.id, bh1.id)
    view.update_area_status()
    assert view.area_status_widget.is_valid is False
    assert "Invalid Boundary" in view.area_status_widget.text


def test_spaces_module_window_title_and_status_bar_integration(
    qtbot: QtBot,
    isolated_runtime_root: Path,
) -> None:
    """SpacesModule syncs window title dirty state and status bar area chip in MainWindow."""
    bus = EventBus()
    db_mgr = DatabaseManager()
    mqtt_svc = MqttService(event_bus=bus)
    cfg = ConfigManager(config_path=isolated_runtime_root / "config.json")
    cfg.set("general", "units", "metric")
    cfg.save_config(cfg.get_all())

    mod_mgr = ModuleManager(event_bus=bus, db_manager=db_mgr)
    mod_mgr.discover_modules()
    assert mod_mgr.load_module("dashboard") is True
    assert mod_mgr.load_module("spaces") is True

    spaces_mod = mod_mgr.get_module("spaces")
    assert isinstance(spaces_mod, SpacesModule)
    assert isinstance(spaces_mod.view, SpacesView)

    window = MainWindow(
        event_bus=bus,
        db_manager=db_mgr,
        mqtt_service=mqtt_svc,
        module_manager=mod_mgr,
        config_manager=cfg,
    )
    qtbot.addWidget(window)
    window.register_loaded_modules()
    window.show()
    qtbot.waitExposed(window)

    try:
        # Initially on Dashboard
        assert window.windowTitle() == "SlotForge — Dashboard"
        assert window.isWindowModified() is False
        assert window.app_status_bar.module_widgets == []

        # Switch to Spaces (blank clean canvas)
        assert window.switch_to_module("spaces") is True
        assert window.windowTitle() == f"SlotForge — {spaces_mod.metadata.name}"
        assert window.isWindowModified() is False
        assert window.app_status_bar.module_widgets == [spaces_mod.view.area_status_widget]

        # Push an edit via undo stack -> untitled dirty state triggers [*] and windowModified=True
        spaces_mod.view.undo_stack.push(
            AddHandleCommand(
                spaces_mod.view.document,
                Point2D(0.0, 0.0),
                on_changed=spaces_mod.view._on_canvas_refresh,
            )
        )
        assert spaces_mod.is_dirty() is True
        assert spaces_mod.get_document_name() == "Untitled.json"
        assert window.windowTitle() == f"SlotForge — {spaces_mod.metadata.name} — Untitled.json[*]"
        assert window.isWindowModified() is True

        # Save to BasementLayout.json -> filename shown and dirty flag cleared
        save_path = isolated_runtime_root / "documents" / "spaces" / "BasementLayout.json"
        assert spaces_mod.view.save_document(save_path) is True
        assert spaces_mod.is_dirty() is False
        assert spaces_mod.get_document_name() == "BasementLayout.json"
        assert (
            window.windowTitle()
            == f"SlotForge — {spaces_mod.metadata.name} — BasementLayout.json[*]"
        )
        assert window.isWindowModified() is False

        # Switch back to Dashboard -> area status chip removed and title reset
        assert window.switch_to_module("dashboard") is True
        assert window.windowTitle() == "SlotForge — Dashboard"
        assert window.isWindowModified() is False
        assert window.app_status_bar.module_widgets == []
    finally:
        window.close()


def test_spaces_module_uninitialized_defaults() -> None:
    """Uninitialized SpacesModule returns clean defaults for title, dirty state, and status bar."""
    meta = ModuleMetadata(id="spaces", name="Spaces", version="1.0.0")
    mod = SpacesModule(meta)
    assert mod.get_document_name() is None
    assert mod.is_dirty() is False
    assert mod.get_status_bar_widgets() == []
