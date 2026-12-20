"""Auto-build geometry: turn blueprint block coordinates and a user-supplied player pose
into bounded visible-GUI movement and aim steps.

Only normal Minecraft controls are used: W to walk, relative mouse motion to turn, right
click to place. This module is pure math and never sends input.

Coordinate conventions match Minecraft:
* yaw 0 faces +Z (south), yaw 90 faces -X (west), yaw -90 faces +X (east), yaw 180 faces -Z (north).
* pitch 0 is level, positive pitch looks down.
* The player pose is the feet position (x, y, z) shown by Minecraft, plus yaw and pitch.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable

EYE_HEIGHT = 1.62
REACH = 4.2
WALK_BLOCKS_PER_SECOND = 4.317
WALK_START_BONUS_MS = 80
MIN_HOLD_MS = 60
MAX_HOLD_MS = 1000
LOOK_DX_LIMIT = 300
LOOK_DY_LIMIT = 220
RING_MARGIN = 1

_COORD_PATTERN = re.compile(r"X\s*[:=]\s*(-?\d+)\s*,\s*Y\s*[:=]\s*(-?\d+)\s*,\s*Z\s*[:=]\s*(-?\d+)")


def wrap_angle(degrees: float) -> float:
    """Wrap an angle to (-180, 180]."""
    return (float(degrees) + 180.0) % 360.0 - 180.0


def parse_target_coords(target_hint: str | None) -> list[tuple[int, int, int]]:
    """Read world block coordinates from a planner target hint (new or legacy format)."""
    out: list[tuple[int, int, int]] = []
    for match in _COORD_PATTERN.finditer(str(target_hint or "")):
        coord = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if coord not in out:
            out.append(coord)
    return out


def aim_angles(eye: tuple[float, float, float], point: tuple[float, float, float]) -> tuple[float, float]:
    """Return the Minecraft (yaw, pitch) needed to look from eye at point."""
    dx = float(point[0]) - float(eye[0])
    dy = float(point[1]) - float(eye[1])
    dz = float(point[2]) - float(eye[2])
    horizontal = math.hypot(dx, dz)
    if horizontal < 1e-6 and abs(dy) < 1e-6:
        return 0.0, 0.0
    yaw = math.degrees(math.atan2(-dx, dz))
    pitch = math.degrees(math.atan2(-dy, max(horizontal, 1e-6)))
    return wrap_angle(yaw), max(-89.0, min(89.0, pitch))


def _bounds(blocks: Iterable[tuple[int, int, int]]) -> tuple[int, int, int, int]:
    xs = [int(b[0]) for b in blocks]
    zs = [int(b[2]) for b in blocks]
    if not xs:
        raise ValueError("blocks are required")
    return min(xs), max(xs), min(zs), max(zs)


def ring_cells(blocks: Iterable[tuple[int, int, int]]) -> list[tuple[int, int]]:
    """Walkable cells on a one-block ring around the blueprint footprint, in a clockwise loop."""
    min_x, max_x, min_z, max_z = _bounds(blocks)
    x0, x1 = min_x - RING_MARGIN, max_x + RING_MARGIN
    z0, z1 = min_z - RING_MARGIN, max_z + RING_MARGIN
    cells: list[tuple[int, int]] = []
    cells.extend((x, z0) for x in range(x0, x1))
    cells.extend((x1, z) for z in range(z0, z1))
    cells.extend((x, z1) for x in range(x1, x0, -1))
    cells.extend((x0, z) for z in range(z1, z0, -1))
    return cells


def cell_center(cell: tuple[int, int]) -> tuple[float, float]:
    return float(cell[0]) + 0.5, float(cell[1]) + 0.5


def nearest_ring_index(x: float, z: float, cells: list[tuple[int, int]]) -> int:
    best_idx = 0
    best_dist = float("inf")
    for idx, cell in enumerate(cells):
        cx, cz = cell_center(cell)
        dist = (cx - x) ** 2 + (cz - z) ** 2
        if dist < best_dist:
            best_dist = dist
            best_idx = idx
    return best_idx


def ring_path(cells: list[tuple[int, int]], start_idx: int, end_idx: int) -> list[tuple[int, int]]:
    """Shortest path around the ring from start_idx to end_idx, inclusive."""
    count = len(cells)
    if count == 0:
        return []
    clockwise = (end_idx - start_idx) % count
    counter = (start_idx - end_idx) % count
    step = 1 if clockwise <= counter else -1
    length = clockwise if step == 1 else counter
    return [cells[(start_idx + step * i) % count] for i in range(length + 1)]


def line_of_sight(eye: tuple[float, float, float], point: tuple[float, float, float], placed_blocks: Iterable[tuple[int, int, int]]) -> bool:
    """True when the straight segment from eye to point crosses no already placed block."""
    placed = set(placed_blocks)
    dx = float(point[0]) - float(eye[0])
    dy = float(point[1]) - float(eye[1])
    dz = float(point[2]) - float(eye[2])
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length < 1e-6 or not placed:
        return True
    steps = max(2, int(length / 0.04))
    for i in range(1, steps):
        t = i / steps
        travelled = t * length
        # Skip samples right at the eye and right at the aimed face.
        if travelled < 0.05 or (length - travelled) < 0.22:
            continue
        px = float(eye[0]) + dx * t
        py = float(eye[1]) + dy * t
        pz = float(eye[2]) + dz * t
        if (math.floor(px), math.floor(py), math.floor(pz)) in placed:
            return False
    return True


def _collapse_waypoints(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Keep only the ends of straight runs in a list of ring cell centers."""
    if len(points) <= 2:
        return list(points)
    out = [points[0]]
    for i in range(1, len(points) - 1):
        ax, az = points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]
        bx, bz = points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]
        if (ax, az) != (bx, bz) and (ax == 0) != (bx == 0):
            out.append(points[i])
        elif abs(ax) > 0 and abs(bx) > 0 and (ax > 0) != (bx > 0):
            out.append(points[i])
        elif abs(az) > 0 and abs(bz) > 0 and (az > 0) != (bz > 0):
            out.append(points[i])
    out.append(points[-1])
    return out


JUMP_EYE_GAIN = 1.15


def support_faces(
    target: tuple[int, int, int],
    placed: set[tuple[int, int, int]],
    min_y: int,
) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
    """Candidate faces to aim at so a new block lands in the target cell.

    Each entry is (face center point, outward normal pointing toward the target cell).
    The block below (or the ground under the lowest layer) gives a top face. Already
    placed same-layer neighbors give side faces.
    """
    x, y, z = target
    faces: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
    if (x, y - 1, z) in placed or y <= min_y:
        faces.append(((x + 0.5, float(y), z + 0.5), (0.0, 1.0, 0.0)))
    for dx, dz, nx, nz in ((1, 0, -1, 0), (-1, 0, 1, 0), (0, 1, 0, -1), (0, -1, 0, 1)):
        if (x + dx, y, z + dz) in placed:
            px = x + 0.5 + (0.5 if dx == 1 else -0.5 if dx == -1 else 0.0)
            pz = z + 0.5 + (0.5 if dz == 1 else -0.5 if dz == -1 else 0.0)
            faces.append(((px, y + 0.5, pz), (float(nx), 0.0, float(nz))))
    return faces


def plan_placement(
    pose: dict[str, Any],
    target: tuple[int, int, int],
    blocks: Iterable[tuple[int, int, int]],
    placed: Iterable[tuple[int, int, int]] = (),
) -> dict[str, Any]:
    """Pick a reachable ring stance, waypoints and aim point for one target block.

    The block is placed by aiming at a visible face of an existing neighbor block, so
    the new block lands in the target cell. Returns {"error": "..."} when no ring
    stance can reach the target with a clear line of sight.
    """
    block_list = [(int(b[0]), int(b[1]), int(b[2])) for b in blocks]
    if not block_list:
        return {"error": "no_blocks"}
    target = (int(target[0]), int(target[1]), int(target[2]))
    placed_set = {(int(p[0]), int(p[1]), int(p[2])) for p in placed}
    if target in placed_set:
        return {"error": "already_placed"}
    min_y = min(b[1] for b in block_list)
    faces = support_faces(target, placed_set, min_y)
    if not faces:
        return {"error": "no_support"}
    cells = ring_cells(block_list)
    px, pz = float(pose.get("x", 0.0)), float(pose.get("z", 0.0))
    feet_y = float(pose.get("y", 0.0))
    current_idx = nearest_ring_index(px, pz, cells)
    count = len(cells)
    best: tuple[tuple[int, float], int, tuple[float, float, float], bool] | None = None
    for idx, cell in enumerate(cells):
        cx, cz = cell_center(cell)
        for point, normal in faces:
            for jump in (False, True):
                eye_y = feet_y + EYE_HEIGHT + (JUMP_EYE_GAIN if jump else 0.0)
                eye = (cx, eye_y, cz)
                side = (eye[0] - point[0]) * normal[0] + (eye[1] - point[1]) * normal[1] + (eye[2] - point[2]) * normal[2]
                if side <= 0.05:
                    continue
                distance = math.sqrt((point[0] - eye[0]) ** 2 + (point[1] - eye[1]) ** 2 + (point[2] - eye[2]) ** 2)
                if distance > REACH or distance < 0.35:
                    continue
                if not line_of_sight(eye, point, placed_set):
                    continue
                clockwise = (idx - current_idx) % count
                steps = min(clockwise, count - clockwise)
                score = (steps, distance + (0.4 if jump else 0.0))
                if best is None or score < best[0]:
                    best = (score, idx, point, jump)
                break  # no need to try jumping when standing already works
    if best is None:
        return {"error": "no_stance"}
    _, stance_idx, aim_point, needs_jump = best
    path = ring_path(cells, current_idx, stance_idx)
    centers = [cell_center(c) for c in path]
    # Skip the first center when the player already stands on it.
    if centers and math.hypot(centers[0][0] - px, centers[0][1] - pz) < 0.35:
        centers = centers[1:]
    waypoints = _collapse_waypoints(centers)
    stance_cell = cells[stance_idx]
    stance_center = cell_center(stance_cell)
    eye = (stance_center[0], feet_y + EYE_HEIGHT + (JUMP_EYE_GAIN if needs_jump else 0.0), stance_center[1])
    yaw, pitch = aim_angles(eye, aim_point)
    return {
        "stance": stance_cell,
        "aim_point": aim_point,
        "waypoints": waypoints,
        "needs_jump": needs_jump,
        "yaw": yaw,
        "pitch": pitch,
    }
