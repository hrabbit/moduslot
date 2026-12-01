"""Tests for the OpenCV/NumPy image analysis and centerline extraction pipeline."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import pytest

from modules.sketcher.vision import (
    TrackImageExtractor,
    evaluate_catmull_rom_spline,
)


def _draw_synthetic_oval(
    width: int = 320,
    height: int = 200,
    thickness: int = 18,
    dark_on_light: bool = True,
) -> np.ndarray:
    """Create a synthetic raster oval (thick solid roadbed or thin line scan)."""
    bg = 255 if dark_on_light else 0
    fg = 20 if dark_on_light else 240
    img = np.full((height, width, 3), bg, dtype=np.uint8)

    # Stadium / oval contour (two straightaways + two semicircular turns)
    pts: list[tuple[int, int]] = []
    r = 55
    cx_left, cx_right, cy = 95, 225, 100
    for k in range(32):
        ang = -math.pi / 2 + math.pi * (k / 32)
        pts.append((round(cx_right + r * math.cos(ang)), round(cy + r * math.sin(ang))))
    for k in range(32):
        ang = math.pi / 2 + math.pi * (k / 32)
        pts.append((round(cx_left + r * math.cos(ang)), round(cy + r * math.sin(ang))))

    poly = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(img, [poly], isClosed=True, color=(fg, fg, fg), thickness=thickness)
    return img


def test_preprocess_polarity_detection_light_and_dark_backgrounds() -> None:
    extractor = TrackImageExtractor()

    light_bg = _draw_synthetic_oval(thickness=16, dark_on_light=True)
    bin_light, inv_light = extractor.preprocess(light_bg)
    assert inv_light is True
    assert np.count_nonzero(bin_light) > 500

    dark_bg = _draw_synthetic_oval(thickness=16, dark_on_light=False)
    bin_dark, inv_dark = extractor.preprocess(dark_bg)
    assert inv_dark is False
    assert np.count_nonzero(bin_dark) > 500


def test_zhang_suen_thinning_reduces_thick_solid_roadbed_to_skeleton() -> None:
    extractor = TrackImageExtractor()
    solid_img = _draw_synthetic_oval(thickness=20, dark_on_light=True)
    binary, _ = extractor.preprocess(solid_img)
    skeleton = extractor.zhang_suen_thinning(binary)

    fg_before = int(np.count_nonzero(binary))
    fg_after = int(np.count_nonzero(skeleton))
    assert fg_after > 100
    assert fg_after < fg_before * 0.25


def test_centerline_extraction_produces_continuous_closed_loop_for_solid_and_line_scans() -> None:
    extractor = TrackImageExtractor()

    for thickness in (20, 3):
        img = _draw_synthetic_oval(thickness=thickness, dark_on_light=True)
        result = extractor.extract_from_array(img, scale_mm_per_px=4.0)
        assert result.is_closed is True
        assert len(result.centerline_points) >= 40
        assert len(result.spline_nodes) >= 8
        assert result.image_size == (320, 200)


def test_spur_pruning_removes_short_scan_artifacts() -> None:
    extractor = TrackImageExtractor(default_min_spur_px=15)

    # Create a clean 1-px rectangular loop with a 10-px protruding spur
    skel = np.zeros((100, 140), dtype=np.uint8)
    skel[20, 20:121] = 255
    skel[80, 20:121] = 255
    skel[20:81, 20] = 255
    skel[20:81, 120] = 255
    # Add a 9-px spur sticking out from top edge
    skel[11:20, 70] = 255

    assert len(extractor.detect_intersections(skel)) >= 1
    pruned = extractor.prune_spurs(skel, min_length_px=15)

    # Spur pixels should be gone while the loop stays intact
    assert np.count_nonzero(pruned[11:20, 70]) == 0
    assert np.count_nonzero(pruned[20, 20:121]) == 101
    assert extractor.detect_intersections(pruned) == []


def test_intersection_detection_on_figure_eight_crossover() -> None:
    extractor = TrackImageExtractor()
    skel = np.zeros((120, 160), dtype=np.uint8)
    cv2.line(skel, (20, 20), (140, 100), 255, 1)
    cv2.line(skel, (20, 100), (140, 20), 255, 1)
    thinned = extractor.zhang_suen_thinning(skel)

    intersections = extractor.detect_intersections(thinned)
    assert len(intersections) >= 1
    cx, cy = intersections[0]
    assert abs(cx - 80.0) < 6.0
    assert abs(cy - 60.0) < 6.0


def test_extract_from_file_roundtrip_and_error_handling(tmp_path: Path) -> None:
    extractor = TrackImageExtractor()
    img_path = tmp_path / "oval_scan.png"
    cv2.imwrite(str(img_path), _draw_synthetic_oval(thickness=14, dark_on_light=True))

    res = extractor.extract_from_file(img_path, scale_mm_per_px=3.0)
    assert res.is_closed is True
    assert len(res.spline_nodes) >= 8

    with pytest.raises(FileNotFoundError):
        extractor.extract_from_file(tmp_path / "missing.png")

    bad_file = tmp_path / "corrupt.png"
    bad_file.write_bytes(b"not an image")
    with pytest.raises(ValueError):
        extractor.extract_from_file(bad_file)


def test_empty_image_and_catmull_rom_edge_cases() -> None:
    extractor = TrackImageExtractor()
    empty = np.zeros((0, 0), dtype=np.uint8)
    res = extractor.extract_from_array(empty)
    assert res.centerline_points == []
    assert res.is_closed is False

    two_pts = evaluate_catmull_rom_spline(
        [(0.0, 0.0), (100.0, 0.0)], closed=False, samples_per_segment=4
    )
    assert len(two_pts) == 5
    assert two_pts[0] == (0.0, 0.0)
    assert two_pts[-1] == (100.0, 0.0)


def test_preprocess_grayscale_bgra_and_open_curve_tracing() -> None:
    extractor = TrackImageExtractor()

    # Grayscale open arc
    gray = np.full((160, 240), 255, dtype=np.uint8)
    cv2.line(gray, (30, 80), (210, 80), 10, 6)
    res_gray = extractor.extract_from_array(gray, scale_mm_per_px=2.0)
    assert res_gray.is_closed is False
    assert len(res_gray.centerline_points) >= 10

    # BGRA image
    bgra = np.full((160, 240, 4), 255, dtype=np.uint8)
    cv2.ellipse(bgra, (120, 80), (80, 45), 0, 0, 360, (15, 15, 15, 255), 10)
    res_bgra = extractor.extract_from_array(bgra, scale_mm_per_px=2.0)
    assert res_bgra.is_closed is True
    assert len(res_bgra.spline_nodes) >= 6
