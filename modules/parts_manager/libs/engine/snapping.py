"""Generic Layer 2 terminal pin alignment and 2D rigid-body transform mathematics."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Transform2D:
    """Rigid 2D Euclidean transform (translation in mm + counter-clockwise rotation in deg)."""

    x: float = 0.0
    y: float = 0.0
    rotation_deg: float = 0.0


@dataclass(frozen=True)
class TerminalAlignment:
    """Result of aligning a local Layer 2 terminal pin against a target world terminal."""

    transform: Transform2D
    residual_mm: float


def transform_point(
    x: float,
    y: float,
    transform: Transform2D,
) -> tuple[float, float]:
    """Apply ``transform`` to a local 2D point ``(x, y)``."""
    rad = math.radians(transform.rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    wx = transform.x + x * cos_a - y * sin_a
    wy = transform.y + x * sin_a + y * cos_a
    return (wx, wy)


def transform_vector(
    dx: float,
    dy: float,
    rotation_deg: float,
) -> tuple[float, float]:
    """Rotate a 2D direction vector ``(dx, dy)`` by ``rotation_deg``."""
    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    return (dx * cos_a - dy * sin_a, dx * sin_a + dy * cos_a)


def align_opposing_normals(
    local_normal: tuple[float, float],
    target_world_normal: tuple[float, float],
) -> float:
    """Return the rotation angle (degrees in [0, 360)) making ``local_normal`` oppose ``target_world_normal``."""
    desired_angle = math.degrees(math.atan2(-target_world_normal[1], -target_world_normal[0]))
    local_angle = math.degrees(math.atan2(local_normal[1], local_normal[0]))
    return (desired_angle - local_angle) % 360.0


def compute_terminal_transform(
    local_terminal_pos: tuple[float, float],
    local_port_normal: tuple[float, float],
    target_world_terminal_pos: tuple[float, float],
    target_world_normal: tuple[float, float],
) -> TerminalAlignment:
    """Compute the exact ``Transform2D`` mating a local terminal onto a target world terminal."""
    rot_deg = align_opposing_normals(local_port_normal, target_world_normal)
    rx, ry = transform_vector(local_terminal_pos[0], local_terminal_pos[1], rot_deg)
    tx = target_world_terminal_pos[0] - rx
    ty = target_world_terminal_pos[1] - ry
    transform = Transform2D(x=tx, y=ty, rotation_deg=rot_deg)
    mated_x, mated_y = transform_point(local_terminal_pos[0], local_terminal_pos[1], transform)
    residual = math.hypot(
        mated_x - target_world_terminal_pos[0],
        mated_y - target_world_terminal_pos[1],
    )
    return TerminalAlignment(transform=transform, residual_mm=residual)


__all__ = [
    "TerminalAlignment",
    "Transform2D",
    "align_opposing_normals",
    "compute_terminal_transform",
    "transform_point",
    "transform_vector",
]
