"""Image analysis, Zhang-Suen skeletonization, and centerline spline extraction pipeline."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

# 8-connected neighbor offsets in clockwise order starting from North
_NEIGHBORS_8: tuple[tuple[int, int], ...] = (
    (-1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
)


@dataclass(frozen=True)
class ExtractionResult:
    """Output of the raster-to-centerline spline extraction pipeline."""

    centerline_points: list[tuple[float, float]]
    spline_nodes: list[tuple[float, float]]
    is_closed: bool
    intersections: list[tuple[float, float]] = field(default_factory=list)
    image_size: tuple[int, int] = (0, 0)
    polarity_inverted: bool = False


def evaluate_catmull_rom_spline(
    control_points: Sequence[tuple[float, float]],
    closed: bool = True,
    samples_per_segment: int = 12,
) -> list[tuple[float, float]]:
    """Evaluate a smooth centripetal/uniform Catmull-Rom spline through ``control_points``."""
    pts = [(float(p[0]), float(p[1])) for p in control_points]
    n = len(pts)
    if n < 2:
        return pts
    if n == 2:
        p0, p1 = pts
        steps = max(2, samples_per_segment)
        return [
            (
                p0[0] + (p1[0] - p0[0]) * (k / steps),
                p0[1] + (p1[1] - p0[1]) * (k / steps),
            )
            for k in range(steps + 1)
        ]

    steps = max(2, samples_per_segment)
    out: list[tuple[float, float]] = []
    seg_count = n if closed else n - 1

    for i in range(seg_count):
        if closed:
            p0 = pts[(i - 1) % n]
            p1 = pts[i % n]
            p2 = pts[(i + 1) % n]
            p3 = pts[(i + 2) % n]
        else:
            p0 = pts[max(0, i - 1)]
            p1 = pts[i]
            p2 = pts[min(n - 1, i + 1)]
            p3 = pts[min(n - 1, i + 2)]

        end_k = steps if (not closed and i == seg_count - 1) else steps - 1
        for k in range(end_k + 1):
            t = k / steps
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * (
                (2.0 * p1[0])
                + (-p0[0] + p2[0]) * t
                + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
                + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3
            )
            y = 0.5 * (
                (2.0 * p1[1])
                + (-p0[1] + p2[1]) * t
                + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
                + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3
            )
            out.append((x, y))
    return out


def _resample_polyline(
    points: Sequence[tuple[float, float]],
    num_samples: int,
    closed: bool = True,
) -> list[tuple[float, float]]:
    """Uniformly resample an ordered polyline by arc length into ``num_samples`` vertices."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 2 or num_samples < 2:
        return pts

    ring = [*pts, pts[0]] if closed else pts
    cum_len = [0.0]
    for i in range(1, len(ring)):
        dx = ring[i][0] - ring[i - 1][0]
        dy = ring[i][1] - ring[i - 1][1]
        cum_len.append(cum_len[-1] + math.hypot(dx, dy))

    total = cum_len[-1]
    if total <= 1e-6:
        return [pts[0]]

    result: list[tuple[float, float]] = []
    denom = num_samples if closed else (num_samples - 1)
    seg_idx = 0
    for i in range(num_samples):
        target = (i / denom) * total
        while seg_idx < len(cum_len) - 2 and cum_len[seg_idx + 1] < target:
            seg_idx += 1
        seg_start = cum_len[seg_idx]
        seg_end = cum_len[seg_idx + 1]
        span = seg_end - seg_start
        frac = 0.0 if span <= 1e-9 else max(0.0, min(1.0, (target - seg_start) / span))
        x = ring[seg_idx][0] + (ring[seg_idx + 1][0] - ring[seg_idx][0]) * frac
        y = ring[seg_idx][1] + (ring[seg_idx + 1][1] - ring[seg_idx][1]) * frac
        result.append((x, y))
    return result


class TrackImageExtractor:
    """Extracts editable track centerline splines from raster scans and diagrams."""

    def __init__(self, default_min_spur_px: int = 15) -> None:
        self._default_min_spur_px = max(1, int(default_min_spur_px))

    def preprocess(self, image: np.ndarray) -> tuple[np.ndarray, bool]:
        """Convert image to denoised binary mask with automatic polarity detection.

        Returns ``(binary_uint8_0_255, polarity_inverted)`` where foreground track
        pixels are ``255`` and background pixels are ``0``.
        """
        if image.size == 0:
            return np.zeros((0, 0), dtype=np.uint8), False

        if image.ndim == 3 and image.shape[2] == 4:
            gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
        elif image.ndim == 3 and image.shape[2] == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image.astype(np.uint8, copy=True)

        # Light bilateral/Gaussian denoising while preserving track edges
        blurred = cv2.GaussianBlur(gray, (3, 3), 0)

        # Automatic polarity detection using border pixel median
        border_pixels = np.concatenate(
            [blurred[0, :], blurred[-1, :], blurred[:, 0], blurred[:, -1]]
        )
        bg_median = float(np.median(border_pixels))
        polarity_inverted = bg_median >= 128.0

        # Otsu global threshold captures solid roadbeds cleanly
        otsu_flag = cv2.THRESH_BINARY_INV if polarity_inverted else cv2.THRESH_BINARY
        _thresh_val, otsu_mask = cv2.threshold(blurred, 0, 255, otsu_flag | cv2.THRESH_OTSU)

        # Adaptive threshold helps with uneven scan lighting on thin line diagrams
        adapt_flag = cv2.THRESH_BINARY_INV if polarity_inverted else cv2.THRESH_BINARY
        block_size = max(11, (min(gray.shape[:2]) // 16) | 1)
        block_size = min(block_size, 51)
        if block_size % 2 == 0:
            block_size += 1
        adaptive_mask = cv2.adaptiveThreshold(
            blurred,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            adapt_flag,
            block_size,
            5,
        )

        # Use Otsu when foreground is cohesive; combine with adaptive for thin scans
        otsu_ratio = float(np.count_nonzero(otsu_mask)) / max(1, otsu_mask.size)
        binary = otsu_mask if 0.005 <= otsu_ratio <= 0.65 else adaptive_mask

        # Close tiny 1-2px scan gaps without collapsing parallel lines
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=1)
        return binary, polarity_inverted

    @staticmethod
    def zhang_suen_thinning(binary: np.ndarray, max_iterations: int = 200) -> np.ndarray:
        """Apply the Zhang-Suen morphological thinning algorithm to a binary mask.

        Returns a ``uint8`` array with ``255`` on 1-pixel medial axis skeleton pixels.
        """
        if binary.size == 0:
            return np.zeros_like(binary, dtype=np.uint8)

        img = (binary > 0).astype(np.uint8)
        # Pad by 1 pixel so 3x3 neighborhood slices never wrap
        padded = np.pad(img, 1, mode="constant", constant_values=0)

        for _ in range(max_iterations):
            changed = False
            for step in (0, 1):
                p2 = padded[:-2, 1:-1]
                p3 = padded[:-2, 2:]
                p4 = padded[1:-1, 2:]
                p5 = padded[2:, 2:]
                p6 = padded[2:, 1:-1]
                p7 = padded[2:, :-2]
                p8 = padded[1:-1, :-2]
                p9 = padded[:-2, :-2]
                center = padded[1:-1, 1:-1]

                neighbors_count = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
                transitions = (
                    ((p2 == 0) & (p3 == 1)).astype(np.uint8)
                    + ((p3 == 0) & (p4 == 1)).astype(np.uint8)
                    + ((p4 == 0) & (p5 == 1)).astype(np.uint8)
                    + ((p5 == 0) & (p6 == 1)).astype(np.uint8)
                    + ((p6 == 0) & (p7 == 1)).astype(np.uint8)
                    + ((p7 == 0) & (p8 == 1)).astype(np.uint8)
                    + ((p8 == 0) & (p9 == 1)).astype(np.uint8)
                    + ((p9 == 0) & (p2 == 1)).astype(np.uint8)
                )

                if step == 0:
                    cond_a = (p2 * p4 * p6) == 0
                    cond_b = (p4 * p6 * p8) == 0
                else:
                    cond_a = (p2 * p4 * p8) == 0
                    cond_b = (p2 * p6 * p8) == 0

                to_delete = (
                    (center == 1)
                    & (neighbors_count >= 2)
                    & (neighbors_count <= 6)
                    & (transitions == 1)
                    & cond_a
                    & cond_b
                )

                if np.any(to_delete):
                    padded[1:-1, 1:-1][to_delete] = 0
                    changed = True

            if not changed:
                break

        return (padded[1:-1, 1:-1] * 255).astype(np.uint8)

    @staticmethod
    def _build_adjacency(
        skeleton: np.ndarray,
    ) -> dict[tuple[int, int], list[tuple[int, int]]]:
        """Build an 8-connected pixel adjacency graph from a binary skeleton."""
        ys, xs = np.nonzero(skeleton > 0)
        pixel_set = {(int(r), int(c)) for r, c in zip(ys, xs, strict=False)}
        adj: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for r, c in pixel_set:
            nbrs = [(r + dr, c + dc) for dr, dc in _NEIGHBORS_8 if (r + dr, c + dc) in pixel_set]
            adj[(r, c)] = nbrs
        return adj

    def prune_spurs(
        self,
        skeleton: np.ndarray,
        min_length_px: int | None = None,
    ) -> np.ndarray:
        """Remove spurious dead-end branches shorter than ``min_length_px``."""
        threshold = self._default_min_spur_px if min_length_px is None else max(1, min_length_px)
        if skeleton.size == 0:
            return skeleton.copy()

        pruned = (skeleton > 0).astype(np.uint8) * 255
        while True:
            adj = self._build_adjacency(pruned)
            endpoints = [node for node, nbrs in adj.items() if len(nbrs) == 1]
            if not endpoints:
                break

            removed_any = False
            for start in endpoints:
                if start not in adj or len(adj[start]) != 1:
                    continue
                branch: list[tuple[int, int]] = [start]
                prev = start
                curr = adj[start][0]
                hit_junction = False

                while len(branch) < threshold:
                    nbrs = adj.get(curr, [])
                    deg = len(nbrs)
                    if deg >= 3:
                        hit_junction = True
                        break
                    if deg == 1:
                        # Isolated short segment (not attached to a loop)
                        branch.append(curr)
                        break
                    next_candidates = [n for n in nbrs if n != prev]
                    if not next_candidates:
                        break
                    branch.append(curr)
                    prev, curr = curr, next_candidates[0]

                if hit_junction and len(branch) < threshold:
                    for r, c in branch:
                        pruned[r, c] = 0
                    removed_any = True

            if not removed_any:
                break
            pruned = self.zhang_suen_thinning(pruned, max_iterations=4)

        return pruned

    def detect_intersections(self, skeleton: np.ndarray) -> list[tuple[float, float]]:
        """Detect crossover/junction nodes (crossing number >= 3) and return ``(x, y)`` coords."""
        if skeleton.size == 0:
            return []

        ys, xs = np.nonzero(skeleton > 0)
        pixel_set = {(int(r), int(c)) for r, c in zip(ys, xs, strict=False)}
        junctions: set[tuple[int, int]] = set()
        for r, c in pixel_set:
            ring = [1 if (r + dr, c + dc) in pixel_set else 0 for dr, dc in _NEIGHBORS_8]
            transitions = sum(1 for idx in range(8) if ring[idx] == 0 and ring[(idx + 1) % 8] == 1)
            if transitions >= 3:
                junctions.add((r, c))

        if not junctions:
            return []

        visited: set[tuple[int, int]] = set()
        centroids: list[tuple[float, float]] = []

        for node in sorted(junctions):
            if node in visited:
                continue
            cluster: list[tuple[int, int]] = []
            queue: deque[tuple[int, int]] = deque([node])
            visited.add(node)
            while queue:
                r, c = queue.popleft()
                cluster.append((r, c))
                for dr, dc in _NEIGHBORS_8:
                    nxt = (r + dr, c + dc)
                    if nxt in junctions and nxt not in visited:
                        visited.add(nxt)
                        queue.append(nxt)
            mean_x = sum(c for _r, c in cluster) / len(cluster)
            mean_y = sum(r for r, _c in cluster) / len(cluster)
            centroids.append((float(mean_x), float(mean_y)))

        return centroids

    def trace_centerline(
        self,
        skeleton: np.ndarray,
    ) -> tuple[list[tuple[float, float]], bool]:
        """Trace the primary connected centerline path/loop from ``skeleton``.

        Returns ``(ordered_xy_points, is_closed)``.
        """
        adj = self._build_adjacency(skeleton)
        if not adj:
            return [], False

        # Find largest connected component to ignore stray text/specks
        visited_cc: set[tuple[int, int]] = set()
        largest_cc: set[tuple[int, int]] = set()
        for node in adj:
            if node in visited_cc:
                continue
            comp: set[tuple[int, int]] = set()
            q: deque[tuple[int, int]] = deque([node])
            visited_cc.add(node)
            while q:
                cur = q.popleft()
                comp.add(cur)
                for nxt in adj[cur]:
                    if nxt not in visited_cc:
                        visited_cc.add(nxt)
                        q.append(nxt)
            if len(comp) > len(largest_cc):
                largest_cc = comp

        if len(largest_cc) < 3:
            return [(float(c), float(r)) for r, c in sorted(largest_cc)], False

        # Prefer starting from an endpoint if open, otherwise a degree-2 pixel on a loop
        endpoints = sorted(n for n in largest_cc if len(adj[n]) == 1)
        deg2_nodes = sorted(n for n in largest_cc if len(adj[n]) == 2)
        start = (
            endpoints[0] if endpoints else (deg2_nodes[0] if deg2_nodes else next(iter(largest_cc)))
        )

        path: list[tuple[int, int]] = [start]
        visited_edges: set[frozenset[tuple[int, int]]] = set()
        visited_nodes: set[tuple[int, int]] = {start}

        curr = start
        prev: tuple[int, int] | None = None
        is_closed = False

        max_steps = len(largest_cc) * 2 + 4
        for _ in range(max_steps):
            candidates = [
                n
                for n in adj[curr]
                if n in largest_cc and frozenset((curr, n)) not in visited_edges
            ]
            if not candidates:
                break

            # Avoid immediate reversal if other options exist
            if prev is not None and len(candidates) > 1:
                non_back = [n for n in candidates if n != prev]
                if non_back:
                    candidates = non_back

            # Check for loop closure back to start once we've traveled far enough
            if len(path) >= 8 and start in candidates:
                is_closed = True
                break

            # Prefer unvisited nodes; at crossovers choose straightest heading
            unvisited = [n for n in candidates if n not in visited_nodes]
            pool = unvisited if unvisited else candidates

            if len(pool) == 1 or prev is None:
                nxt = pool[0]
            else:
                # Look back up to 4 steps for a stable heading vector
                ref_idx = max(0, len(path) - 5)
                vr = curr[0] - path[ref_idx][0]
                vc = curr[1] - path[ref_idx][1]
                v_norm = math.hypot(vr, vc) or 1.0

                def _heading_score(
                    cand: tuple[int, int],
                    _curr: tuple[int, int] = curr,
                    _vr: float = vr,
                    _vc: float = vc,
                    _vn: float = v_norm,
                ) -> float:
                    dr = cand[0] - _curr[0]
                    dc = cand[1] - _curr[1]
                    d_norm = math.hypot(dr, dc) or 1.0
                    return (_vr * dr + _vc * dc) / (_vn * d_norm)

                nxt = max(pool, key=_heading_score)

            visited_edges.add(frozenset((curr, nxt)))
            visited_nodes.add(nxt)
            path.append(nxt)
            prev = curr
            curr = nxt

        # Also check geometric proximity between endpoints for closure
        if not is_closed and len(path) >= 8:
            end_dist = math.hypot(path[-1][0] - path[0][0], path[-1][1] - path[0][1])
            if end_dist <= 4.0:
                is_closed = True

        xy_points = [(float(c), float(r)) for r, c in path]
        return xy_points, is_closed

    def fit_parametric_spline(
        self,
        points: Sequence[tuple[float, float]],
        closed: bool = True,
        num_control_nodes: int = 24,
        samples_per_segment: int = 6,
    ) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
        """Fit ordered centerline points into a smooth Catmull-Rom parametric spline.

        Returns ``(dense_centerline_points, editable_spline_nodes)``.
        """
        if len(points) < 3:
            pts = [(float(p[0]), float(p[1])) for p in points]
            return pts, pts

        node_count = max(4, min(num_control_nodes, len(points) // 2))
        control_nodes = _resample_polyline(points, node_count, closed=closed)
        dense = evaluate_catmull_rom_spline(
            control_nodes,
            closed=closed,
            samples_per_segment=samples_per_segment,
        )
        return dense, control_nodes

    def extract_from_array(
        self,
        image: np.ndarray,
        scale_mm_per_px: float = 1.0,
        min_spur_px: int | None = None,
        num_control_nodes: int = 24,
    ) -> ExtractionResult:
        """Run the full extraction pipeline on an in-memory OpenCV image array."""
        if image.size == 0:
            return ExtractionResult([], [], False, [], (0, 0), False)

        h, w = int(image.shape[0]), int(image.shape[1])
        binary, inverted = self.preprocess(image)
        skeleton = self.zhang_suen_thinning(binary)
        pruned = self.prune_spurs(skeleton, min_length_px=min_spur_px)
        intersections = self.detect_intersections(pruned)
        raw_path, is_closed = self.trace_centerline(pruned)
        dense_pts, nodes = self.fit_parametric_spline(
            raw_path,
            closed=is_closed,
            num_control_nodes=num_control_nodes,
        )

        scale = float(scale_mm_per_px) if scale_mm_per_px > 0 else 1.0
        scaled_dense = [(x * scale, y * scale) for x, y in dense_pts]
        scaled_nodes = [(x * scale, y * scale) for x, y in nodes]
        scaled_intersections = [(x * scale, y * scale) for x, y in intersections]

        return ExtractionResult(
            centerline_points=scaled_dense,
            spline_nodes=scaled_nodes,
            is_closed=is_closed,
            intersections=scaled_intersections,
            image_size=(w, h),
            polarity_inverted=inverted,
        )

    def extract_from_file(
        self,
        path: Path | str,
        scale_mm_per_px: float = 1.0,
        min_spur_px: int | None = None,
        num_control_nodes: int = 24,
    ) -> ExtractionResult:
        """Load an image from disk and run the full centerline extraction pipeline."""
        file_path = Path(path)
        if not file_path.is_file():
            msg = f"Image file not found: {file_path}"
            raise FileNotFoundError(msg)
        img = cv2.imread(str(file_path), cv2.IMREAD_UNCHANGED)
        if img is None:
            msg = f"Failed to decode image file: {file_path}"
            raise ValueError(msg)
        return self.extract_from_array(
            img,
            scale_mm_per_px=scale_mm_per_px,
            min_spur_px=min_spur_px,
            num_control_nodes=num_control_nodes,
        )
