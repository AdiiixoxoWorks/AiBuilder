"""Deterministic voxel blueprints: generation, validation, terrain adaptation, materials.

Coordinate convention (single source of truth for planner, API and engine):

* Local voxel coordinates are integers: ``x`` in ``0..width-1`` (local right),
  ``z`` in ``0..depth-1`` (local depth; the FRONT facade is the ``z = depth-1``
  face) and ``y`` in ``0..height-1`` (up).
* ``dimensions`` are block counts, never maximum offsets.
* ``origin`` is the world coordinate of local ``(0, 0, 0)``.
* ``orientation`` rotates the footprint around Y and defines which world
  direction the local front face points to:

  - ``south``: world offset (dx, dz) = (x, z); front faces +Z (south)
  - ``north``: world offset (dx, dz) = (width-1-x, depth-1-z); front faces -Z
  - ``east``:  world offset (dx, dz) = (z, width-1-x); front faces +X
  - ``west``:  world offset (dx, dz) = (depth-1-z, x); front faces -X

  For ``east``/``west`` the world X span equals local ``depth`` and the world Z
  span equals local ``width``.

This module never sends input to Minecraft. It validates a proposed voxel list
before it can be previewed, approved or converted into guided steps.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from typing import Any, Iterable

from .materials import CATALOG, display_name
from .util import new_id, now_iso

MAX_WIDTH = 41
MAX_DEPTH = 41
MAX_HEIGHT = 40
MAX_BLOCKS = 50_000
MAX_OBSERVATIONS = 5_000
ORIENTATIONS = {"north", "east", "south", "west"}
OBSERVATION_STATUSES = {"confirmed", "estimated", "unknown"}
TERRAIN_STRATEGIES = {"stepped_fill", "support_pillars"}
ROOF_STYLES = {"stepped", "flat"}

PHASE_ORDER = [
    "phase_site",
    "phase_terrain",
    "phase_foundation",
    "phase_structure",
    "phase_roof",
    "phase_details",
    "phase_inspect",
]

ROLE_PHASE = {
    "foundation": "phase_foundation",
    "floor": "phase_foundation",
    "support": "phase_foundation",
    "wall": "phase_structure",
    "walls": "phase_structure",
    "framing": "phase_structure",
    "structure": "phase_structure",
    "roof": "phase_roof",
    "stair": "phase_roof",
    "stairs": "phase_roof",
    "trim": "phase_roof",
    "accent": "phase_roof",
    "window": "phase_details",
    "door": "phase_details",
    "lighting": "phase_details",
    "decoration": "phase_details",
}

CATEGORY_FOR_ROLE = {
    "foundation": "foundation",
    "floor": "floor",
    "support": "foundation",
    "wall": "wall",
    "walls": "wall",
    "framing": "support",
    "structure": "support",
    "roof": "roof",
    "stair": "stair",
    "stairs": "stair",
    "trim": "decoration",
    "accent": "decoration",
    "window": "window",
    "door": "door",
    "lighting": "lighting",
    "decoration": "decoration",
}

# Minecraft stack sizes that differ from 64. Unknown items keep 64.
STACK_SIZE_OVERRIDES = {
    "sign": 16,
    "hanging_sign": 16,
    "ender_pearl": 16,
    "snowball": 16,
    "egg": 16,
    "banner": 16,
    "bucket": 1,
    "water_bucket": 1,
    "lava_bucket": 1,
    "milk_bucket": 1,
    "boat": 1,
    "minecart": 1,
    "saddle": 1,
    "bow": 1,
    "crossbow": 1,
    "fishing_rod": 1,
    "shield": 1,
    "bed": 1,
}
STACK_SIZE_SUFFIXES = ("_boat", "_sign", "_bucket", "_sword", "_pickaxe", "_axe", "_shovel", "_hoe", "_helmet", "_chestplate", "_leggings", "_boots")


class BlueprintValidationError(ValueError):
    """Raised when a blueprint cannot be safely accepted."""


# --------------------------------------------------------------------------- validation


def validate_blueprint(
    *,
    dimensions: dict[str, Any],
    blocks: Iterable[dict[str, Any]],
    origin: dict[str, Any] | None = None,
    orientation: str = "south",
    allowed_materials: set[str] | None = None,
    require_non_empty: bool = True,
) -> dict[str, Any]:
    """Validate voxels and derive layers/material totals from the block list."""
    if not isinstance(dimensions, dict):
        raise BlueprintValidationError("dimensions must be an object")
    parsed_dimensions: dict[str, int] = {}
    for key, minimum, maximum in (
        ("width", 3, MAX_WIDTH),
        ("height", 3, MAX_HEIGHT),
        ("depth", 3, MAX_DEPTH),
    ):
        value = dimensions.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise BlueprintValidationError(f"dimensions.{key} must be an integer")
        if not minimum <= value <= maximum:
            raise BlueprintValidationError(
                f"dimensions.{key} must be between {minimum} and {maximum}"
            )
        parsed_dimensions[key] = value

    if orientation not in ORIENTATIONS:
        raise BlueprintValidationError("orientation must be north, east, south, or west")

    origin = origin or {"x": 0, "y": 0, "z": 0}
    if not isinstance(origin, dict) or any(
        isinstance(origin.get(axis), bool) or not isinstance(origin.get(axis), int)
        for axis in ("x", "y", "z")
    ):
        raise BlueprintValidationError("origin must contain integer x, y, and z values")

    material_allowlist = allowed_materials if allowed_materials is not None else set(CATALOG)
    unique: dict[tuple[int, int, int], dict[str, Any]] = {}
    material_counts: Counter[str] = Counter()
    layer_counts: Counter[int] = Counter()

    for index, raw in enumerate(blocks):
        if index >= MAX_BLOCKS:
            raise BlueprintValidationError(f"blueprint exceeds {MAX_BLOCKS} blocks")
        if not isinstance(raw, dict):
            raise BlueprintValidationError(f"block {index} must be an object")
        coords: list[int] = []
        for axis in ("x", "y", "z"):
            value = raw.get(axis)
            if isinstance(value, bool) or not isinstance(value, int):
                raise BlueprintValidationError(f"block {index} {axis} must be an integer")
            coords.append(value)
        x, y, z = coords
        if not (0 <= x < parsed_dimensions["width"]):
            raise BlueprintValidationError(f"block {index} x is outside blueprint dimensions")
        if not (0 <= y < parsed_dimensions["height"]):
            raise BlueprintValidationError(f"block {index} y is outside blueprint dimensions")
        if not (0 <= z < parsed_dimensions["depth"]):
            raise BlueprintValidationError(f"block {index} z is outside blueprint dimensions")

        material = raw.get("material_id")
        if not isinstance(material, str) or material not in material_allowlist:
            raise BlueprintValidationError(f"block {index} uses unsupported material: {material!r}")
        key = (x, y, z)
        if key in unique:
            raise BlueprintValidationError(f"duplicate block position: {x},{y},{z}")

        block: dict[str, Any] = {"x": x, "y": y, "z": z, "material_id": material}
        if isinstance(raw.get("role"), str):
            block["role"] = raw["role"][:80]
        confidence = raw.get("confidence")
        if confidence is not None:
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise BlueprintValidationError(f"block {index} confidence must be between 0 and 1")
            block["confidence"] = float(confidence)
        unique[key] = block
        material_counts[material] += 1
        layer_counts[y] += 1

    if require_non_empty and not unique:
        raise BlueprintValidationError("blueprint must contain at least one block")

    layers = [
        {"y": y, "label": "Foundation / floor" if y == 0 else f"Layer Y={y}", "block_count": layer_counts[y]}
        for y in sorted(layer_counts)
    ]
    material_totals = [
        {"material_id": material, "count": count}
        for material, count in sorted(material_counts.items())
    ]
    return {
        "schema_version": 1,
        "dimensions": parsed_dimensions,
        "origin": {axis: origin[axis] for axis in ("x", "y", "z")},
        "orientation": orientation,
        "blocks": list(unique.values()),
        "layers": layers,
        "material_totals": material_totals,
        "block_count": len(unique),
    }


def transform_block_to_world(
    block: dict[str, Any],
    *,
    origin: dict[str, int],
    dimensions: dict[str, int],
    orientation: str,
    bounds: dict[str, dict[str, int]] | None = None,
) -> dict[str, int]:
    """Transform a local voxel to world coordinates and optionally enforce bounds."""
    if orientation not in ORIENTATIONS:
        raise BlueprintValidationError("orientation must be north, east, south, or west")
    x, y, z = block.get("x"), block.get("y"), block.get("z")
    if any(isinstance(v, bool) or not isinstance(v, int) for v in (x, y, z)):
        raise BlueprintValidationError("block coordinates must be integers")
    if not (0 <= x < dimensions["width"] and 0 <= y < dimensions["height"] and 0 <= z < dimensions["depth"]):
        raise BlueprintValidationError("block is outside blueprint dimensions")

    if orientation == "south":
        dx, dz = x, z
    elif orientation == "north":
        dx, dz = dimensions["width"] - 1 - x, dimensions["depth"] - 1 - z
    elif orientation == "east":
        # Local +Z (front) points to world +X.
        dx, dz = z, dimensions["width"] - 1 - x
    else:  # west: local +Z (front) points to world -X
        dx, dz = dimensions["depth"] - 1 - z, x

    world = {"x": origin["x"] + dx, "y": origin["y"] + y, "z": origin["z"] + dz}
    if bounds:
        for axis in ("x", "y", "z"):
            low, high = bounds[axis]["min"], bounds[axis]["max"]
            if not low <= world[axis] <= high:
                raise BlueprintValidationError(
                    f"transformed block {axis}={world[axis]} is outside inclusive world bounds {low}..{high}"
                )
    return world


def world_bounds_for(origin: dict[str, int], dimensions: dict[str, int], orientation: str) -> dict[str, dict[str, int]]:
    """Inclusive world-space bounding box for a blueprint placed at origin."""
    if orientation in ("east", "west"):
        span_x, span_z = dimensions["depth"], dimensions["width"]
    else:
        span_x, span_z = dimensions["width"], dimensions["depth"]
    return {
        "x": {"min": origin["x"], "max": origin["x"] + span_x - 1},
        "y": {"min": origin["y"], "max": origin["y"] + dimensions["height"] - 1},
        "z": {"min": origin["z"], "max": origin["z"] + span_z - 1},
    }


def normalize_bounds(corner_a: dict[str, Any], corner_b: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Convert two opposite inclusive world corners into ordered bounds."""
    for label, corner in (("corner_a", corner_a), ("corner_b", corner_b)):
        if not isinstance(corner, dict):
            raise BlueprintValidationError(f"{label} must be an object")
        for axis in ("x", "y", "z"):
            value = corner.get(axis)
            if isinstance(value, bool) or not isinstance(value, int):
                raise BlueprintValidationError(f"{label}.{axis} must be an integer")
    return {
        axis: {"min": min(corner_a[axis], corner_b[axis]), "max": max(corner_a[axis], corner_b[axis])}
        for axis in ("x", "y", "z")
    }


def dimensions_from_bounds(
    bounds: dict[str, dict[str, int]],
    orientation: str,
    *,
    height_override: int | None = None,
) -> tuple[dict[str, int], dict[str, int], dict[str, dict[str, int]]]:
    """Derive local blueprint dimensions and origin from inclusive world bounds."""
    if orientation not in ORIENTATIONS:
        raise BlueprintValidationError("orientation must be north, east, south, or west")
    span_x = bounds["x"]["max"] - bounds["x"]["min"] + 1
    span_y = bounds["y"]["max"] - bounds["y"]["min"] + 1
    span_z = bounds["z"]["max"] - bounds["z"]["min"] + 1
    height = span_y if height_override is None else int(height_override)
    if isinstance(height_override, bool):
        raise BlueprintValidationError("height_override must be an integer")
    if height < 3 or height > MAX_HEIGHT:
        raise BlueprintValidationError(f"height must be between 3 and {MAX_HEIGHT}")
    if height > span_y:
        raise BlueprintValidationError(
            f"height_override {height} does not fit inside the selected Y bounds ({span_y} blocks)"
        )
    if orientation in ("east", "west"):
        width, depth = span_z, span_x
    else:
        width, depth = span_x, span_z
    dimensions = {"width": width, "height": height, "depth": depth}
    origin = {"x": bounds["x"]["min"], "y": bounds["y"]["min"], "z": bounds["z"]["min"]}
    effective_bounds = {
        "x": dict(bounds["x"]),
        "y": {"min": bounds["y"]["min"], "max": bounds["y"]["min"] + height - 1},
        "z": dict(bounds["z"]),
    }
    # Validate ranges using the canonical validator (raises a clear message).
    validate_blueprint(dimensions=dimensions, blocks=[{"x": 0, "y": 0, "z": 0, "material_id": next(iter(CATALOG))}], origin=origin, orientation=orientation, require_non_empty=False)
    return dimensions, origin, effective_bounds


# --------------------------------------------------------------------------- materials


def stack_size_for(material_id: str) -> int:
    mid = material_id.replace("minecraft:", "").split(":")[-1]
    if mid in STACK_SIZE_OVERRIDES:
        return STACK_SIZE_OVERRIDES[mid]
    for base, size in STACK_SIZE_OVERRIDES.items():
        if mid == base or mid.endswith("_" + base):
            return size
    if any(mid.endswith(suffix) for suffix in STACK_SIZE_SUFFIXES):
        return 1
    return 64


def material_stack_report(material_id: str, count: int) -> dict[str, Any]:
    size = stack_size_for(material_id)
    stacks, rest = divmod(int(count), size)
    return {"stack_size": size, "stacks": stacks, "remainder": rest}


def build_material_checklist(material_totals: Iterable[dict[str, Any]], roles: dict[str, str] | None = None, *, mode: str = "creative") -> list[dict[str, Any]]:
    """Exact block totals with stack report, category and a labelled reserve suggestion."""
    roles = roles or {}
    checklist: list[dict[str, Any]] = []
    for item in sorted(material_totals, key=lambda m: (-int(m["count"]), m["material_id"])):
        mid = item["material_id"]
        count = int(item["count"])
        role = roles.get(mid, "wall")
        meta = CATALOG.get(mid)
        report = material_stack_report(mid, count)
        reserve = max(1, math.ceil(count * 0.05)) if count >= 8 else 0
        checklist.append(
            {
                "material_id": mid,
                "name": meta.name if meta else display_name(mid),
                "required": count,
                "role": role,
                "category": meta.category if meta else "block",
                "required_material": True,
                "optional": False,
                "reserve_recommended": reserve,
                "reserve_optional": reserve > 0,
                "stack_size": report["stack_size"],
                "stacks": report["stacks"],
                "remainder": report["remainder"],
                "unit": "items" if meta and meta.id in ("torch", "lantern") else "blocks",
                "phase_id": ROLE_PHASE.get(role, "phase_structure"),
            }
        )
    return checklist


def design_hash(*, dimensions: dict[str, int], orientation: str, origin: dict[str, int], blocks: list[dict[str, Any]]) -> str:
    payload = {
        "dimensions": {k: int(dimensions[k]) for k in ("width", "height", "depth")},
        "orientation": orientation,
        "origin": {k: int(origin[k]) for k in ("x", "y", "z")},
        "blocks": sorted(
            [[b["x"], b["y"], b["z"], b["material_id"], b.get("role", "")] for b in blocks],
            key=lambda row: (row[1], row[2], row[0], row[3]),
        ),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- palette


def normalize_palette(palette: Iterable[Any] | None, variant: str = "house") -> list[dict[str, str]]:
    """Return [{material_id, role}] from PaletteEntry dumps, dicts or material id strings."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in palette or []:
        material_id = ""
        role = ""
        if isinstance(entry, str):
            material_id = entry
        elif isinstance(entry, dict):
            material_id = str(entry.get("material_id") or entry.get("minecraft_id") or entry.get("id") or "")
            role = str(entry.get("role") or "")
        else:
            material_id = str(getattr(entry, "minecraft_id", getattr(entry, "material_id", "")) or "")
            role = str(getattr(entry, "role", "") or "")
        material_id = material_id.replace("minecraft:", "").strip()
        if not material_id or material_id not in CATALOG or material_id in seen:
            continue
        seen.add(material_id)
        out.append({"material_id": material_id, "role": role or _default_role_for_variant(material_id, variant)})
        if len(out) >= 9:
            break
    if out and not any(e["role"] == "foundation" for e in out):
        # Ensure a foundation material exists even for a short explicit palette.
        for candidate in ("stone_bricks", "cobblestone", "stone"):
            if candidate in CATALOG and candidate not in seen:
                if len(out) >= 9:
                    out.pop()
                out.append({"material_id": candidate, "role": "foundation"})
                seen.add(candidate)
                break
    return out


def _default_role_for_variant(material_id: str, variant: str) -> str:
    hints = {
        "japanese": [("stone_bricks", "foundation"), ("dark_oak_planks", "walls"), ("dark_oak_log", "framing"), ("dark_oak_stairs", "roof"), ("glass", "window"), ("dark_oak_door", "door"), ("lantern", "lighting"), ("red_concrete", "accent"), ("dark_oak_slab", "trim")],
        "castle": [("deepslate_bricks", "foundation"), ("stone_bricks", "walls"), ("dark_oak_log", "framing"), ("dark_oak_stairs", "roof"), ("glass", "window"), ("dark_oak_door", "door"), ("lantern", "lighting")],
        "cabin": [("cobblestone", "foundation"), ("oak_planks", "walls"), ("oak_log", "framing"), ("dark_oak_stairs", "roof"), ("glass", "window"), ("dark_oak_door", "door"), ("torch", "lighting")],
        "modern": [("stone_bricks", "foundation"), ("smooth_stone", "walls"), ("dark_oak_log", "framing"), ("quartz_block", "roof"), ("glass", "window"), ("dark_oak_door", "door"), ("lantern", "lighting")],
        "house": [("stone_bricks", "foundation"), ("dark_oak_planks", "walls"), ("dark_oak_log", "framing"), ("dark_oak_stairs", "roof"), ("glass", "window"), ("dark_oak_door", "door"), ("lantern", "lighting")],
    }.get(variant, [])
    for mid, role in hints:
        if mid == material_id:
            return role
    if material_id.endswith("_stairs") or material_id.endswith("_slab"):
        return "roof"
    if material_id.startswith("glass"):
        return "window"
    if material_id.endswith("_door") or material_id.endswith("_trapdoor"):
        return "door"
    if material_id in ("lantern", "torch", "glowstone", "sea_lantern"):
        return "lighting"
    if material_id.endswith("_log"):
        return "framing"
    if material_id.endswith("_planks"):
        return "walls"
    if material_id in ("stone_bricks", "deepslate_bricks", "cobblestone", "stone", "polished_andesite"):
        return "foundation"
    return "accent"


def _role_materials(palette: list[dict[str, str]], base_blocks: list[dict[str, Any]] | None = None) -> dict[str, str]:
    """Pick one material per structural role. Used materials stay inside the palette when possible."""
    by_role: dict[str, str] = {}
    for entry in palette:
        role = entry.get("role") or ""
        mid = entry.get("material_id") or ""
        if role and role not in by_role and mid in CATALOG:
            by_role[role] = mid
    # Fall back to block roles (used after edits that changed roles).
    for block in base_blocks or []:
        role = block.get("role") or ""
        if role and role not in by_role and block.get("material_id") in CATALOG:
            by_role[role] = block["material_id"]
    allowed = [e["material_id"] for e in palette if e.get("material_id") in CATALOG]
    defaults = {
        "foundation": ("stone_bricks", "cobblestone", "stone"),
        "walls": ("dark_oak_planks", "oak_planks", "spruce_planks"),
        "framing": ("dark_oak_log", "oak_log", "spruce_log"),
        "roof": ("dark_oak_stairs", "red_concrete", "quartz_block"),
        "window": ("glass",),
        "door": ("dark_oak_door",),
        "lighting": ("lantern", "torch"),
        "trim": ("dark_oak_slab", "dark_oak_planks"),
        "accent": ("red_concrete", "red_wool"),
    }
    out: dict[str, str] = {}
    used: set[str] = set()

    def pick(role: str) -> str:
        direct = by_role.get(role) or by_role.get({"walls": "wall", "framing": "structure", "roof": "stair"}.get(role, role), "")
        if direct in CATALOG and (not allowed or direct in allowed):
            return direct
        pool = allowed + [m for m in defaults.get(role, ()) if m in CATALOG]
        for candidate in defaults.get(role, ()):
            if candidate in pool and (not allowed or candidate in allowed) and candidate not in used:
                return candidate
        for candidate in pool:
            if candidate in CATALOG and candidate not in used:
                return candidate
        if direct in CATALOG:
            return direct
        for candidate in defaults.get(role, ()) + tuple(allowed):
            if candidate in CATALOG:
                return candidate
        return "cobblestone"

    # Structural roles first so trim/accent do not consume the only wall material.
    for role in ("foundation", "walls", "framing", "roof", "window", "door", "lighting", "trim", "accent"):
        chosen = pick(role)
        out[role] = chosen
        used.add(chosen)
    return out


# --------------------------------------------------------------------------- generation


def _shape_roof_layers(height: int) -> tuple[int, int]:
    """Return (wall_top_y, roof_layers) for a height of at least 3."""
    roof_layers = 1 if height <= 4 else (2 if height <= 7 else 3)
    roof_layers = max(1, min(roof_layers, height - 2))
    wall_top = height - 1 - roof_layers
    return wall_top, roof_layers


def generate_blocks(
    *,
    dimensions: dict[str, int],
    palette: list[dict[str, str]],
    variant: str = "house",
    style_options: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Deterministically build a voxel house shell from dimensions and palette roles.

    The FRONT facade is local z = depth - 1. Layer y=0 is always the complete
    foundation/floor layer. Walls, doorway, windows, lighting and roof are added
    on top. No hidden room is invented.
    """
    style_options = style_options or {}
    width = int(dimensions["width"])
    height = int(dimensions["height"])
    depth = int(dimensions["depth"])
    mats = _role_materials(palette)
    detail = str(style_options.get("detail") or "balanced")
    roof_style = str(style_options.get("roof_style") or "stepped")
    roof_mat = mats["roof"] if mats["roof"] in CATALOG else mats["walls"]
    foundation_mat = mats["foundation"]
    wall_mat = mats["walls"]
    frame_mat = mats["framing"]
    window_mat = mats["window"]
    door_mat = mats["door"]
    light_mat = mats["lighting"]
    trim_mat = mats["trim"] if mats["trim"] in CATALOG else None
    accent_mat = mats["accent"] if mats["accent"] in CATALOG else None

    blocks: dict[tuple[int, int, int], dict[str, Any]] = {}

    def put(x: int, y: int, z: int, material: str, role: str, confidence: float = 1.0) -> None:
        if not (0 <= x < width and 0 <= y < height and 0 <= z < depth):
            return
        if material not in CATALOG:
            return
        key = (x, y, z)
        if key in blocks:
            return
        blocks[key] = {
            "x": x,
            "y": y,
            "z": z,
            "material_id": material,
            "role": role,
            "category": CATEGORY_FOR_ROLE.get(role, "wall"),
            "phase": ROLE_PHASE.get(role, "phase_structure"),
            "confidence": confidence,
        }

    # Layer 0: complete foundation / flooring footprint.
    for x in range(width):
        for z in range(depth):
            put(x, 0, z, foundation_mat, "foundation")

    wall_top, roof_layers = _shape_roof_layers(height)
    door_x = width // 2
    door_height = 2 if wall_top >= 2 else 1
    window_y = 2 if wall_top >= 2 else None

    def perimeter_cells() -> list[tuple[int, int]]:
        cells: list[tuple[int, int]] = []
        for x in range(width):
            for z in range(depth):
                if x in (0, width - 1) or z in (0, depth - 1):
                    cells.append((x, z))
        return cells

    # Walls: framing at corners, accent/trim top band, door and windows.
    window_cells: set[tuple[int, int]] = set()
    if window_y is not None:
        # Front and back walls: every second interior column, skipping the doorway.
        for x in range(1, width - 1):
            if x == door_x:
                continue
            if detail == "simple" and (x - 1) % 3 != 0:
                continue
            if detail != "detailed" and x % 2 == 0:
                continue
            window_cells.add((x, depth - 1))
            window_cells.add((x, 0))
        # Side walls.
        if detail != "simple":
            for z in range(1, depth - 1):
                if z % 2 == 1:
                    window_cells.add((0, z))
                    window_cells.add((width - 1, z))

    for y in range(1, wall_top + 1):
        for x, z in perimeter_cells():
            is_corner = x in (0, width - 1) and z in (0, depth - 1)
            is_front = z == depth - 1
            # Doorway on the front wall.
            if is_front and x == door_x and y <= door_height:
                put(x, y, z, door_mat, "door")
                continue
            if is_corner:
                # Top trim band replaces framing only when a trim material exists.
                if y == wall_top and trim_mat and trim_mat != frame_mat:
                    put(x, y, z, trim_mat, "trim")
                else:
                    put(x, y, z, frame_mat, "framing")
                continue
            if y == window_y and (x, z) in window_cells:
                put(x, y, z, window_mat, "window")
                continue
            if y == wall_top and accent_mat and variant in ("japanese", "modern", "castle") and detail != "simple":
                put(x, y, z, accent_mat, "accent")
                continue
            if y == wall_top and trim_mat and detail == "detailed":
                put(x, y, z, trim_mat, "trim")
                continue
            put(x, y, z, wall_mat, "wall")

    # Lighting: one lantern above the doorway, plus interior lights in larger rooms.
    if wall_top >= 2:
        put(door_x, wall_top, depth - 1, light_mat, "lighting")
    else:
        put(door_x, 1, max(0, depth - 2), light_mat, "lighting") if depth >= 3 and width >= 3 else None
    if detail != "simple" and width >= 5 and depth >= 5 and wall_top >= 2:
        put(1, 1, 1, light_mat, "lighting")
        put(width - 2, 1, depth - 2, light_mat, "lighting")

    # Roof: stepped layers inset from the wall top, or a flat roof filling the top.
    if roof_style == "flat" or roof_layers == 1:
        roof_start = wall_top + 1
        for x in range(width):
            for z in range(depth):
                put(x, roof_start, z, roof_mat, "roof")
        # Optional parapet accent on flat roofs.
        if accent_mat and detail != "simple" and roof_start + 0 < height and wall_top + 1 < height:
            for x, z in perimeter_cells():
                put(x, roof_start, z, accent_mat, "accent")
    else:
        for layer in range(roof_layers):
            y = wall_top + 1 + layer
            inset = layer
            x0, x1 = inset, width - 1 - inset
            z0, z1 = inset, depth - 1 - inset
            if x0 > x1 or z0 > z1:
                break
            for x in range(x0, x1 + 1):
                for z in range(z0, z1 + 1):
                    is_edge = x in (x0, x1) or z in (z0, z1)
                    role = "stair" if ("stairs" in roof_mat and is_edge) else "roof"
                    put(x, y, z, roof_mat, role)
        # Ridge accent on the topmost roof layer for larger builds.
        if accent_mat and roof_layers >= 2 and detail != "simple":
            top_y = wall_top + roof_layers
            if top_y < height:
                cx = width // 2
                for z in range(roof_layers, depth - roof_layers):
                    put(cx, top_y, z, accent_mat, "decoration")

    return list(blocks.values())


def finalize_blueprint(
    *,
    blocks: list[dict[str, Any]],
    dimensions: dict[str, int],
    origin: dict[str, int],
    orientation: str,
    bounds: dict[str, dict[str, int]] | None,
    palette: list[dict[str, str]],
    variant: str,
    construction_mode: str,
    generation: dict[str, Any],
    uncertainties: list[str] | None = None,
    warnings: list[str] | None = None,
    terrain: dict[str, Any] | None = None,
    terrain_changes: dict[str, Any] | None = None,
    protected_areas: list[dict[str, Any]] | None = None,
    confidence: float = 0.85,
    observation_status: str = "known",
    provider_used: str = "deterministic",
    project_id: str | None = None,
    source_plan_id: str | None = None,
    version: int = 1,
    blueprint_id: str | None = None,
    created_at: str | None = None,
    status: str = "validated",
) -> dict[str, Any]:
    """Validate blocks, attach world coordinates, layers, materials and metadata."""
    validated = validate_blueprint(
        dimensions=dimensions,
        blocks=blocks,
        origin=origin,
        orientation=orientation,
    )
    effective_bounds = bounds or world_bounds_for(validated["origin"], validated["dimensions"], orientation)
    enriched_blocks: list[dict[str, Any]] = []
    for block in validated["blocks"]:
        world = transform_block_to_world(
            block,
            origin=validated["origin"],
            dimensions=validated["dimensions"],
            orientation=orientation,
            bounds=effective_bounds,
        )
        role = block.get("role") or "wall"
        role = {"walls": "wall", "stairs": "stair", "support": "support", "floor": "foundation"}.get(role, role)
        category = CATEGORY_FOR_ROLE.get(role, "wall")
        enriched_blocks.append(
            {
                **block,
                "role": role,
                "category": category,
                "layer": block["y"],
                "phase": ROLE_PHASE.get(role, "phase_structure"),
                "world": world,
            }
        )
    # Keep a stable coordinate order for persistence and step generation.
    enriched_blocks.sort(key=lambda b: (b["y"], b["z"], b["x"], b["material_id"]))

    role_of_material: dict[str, str] = {}
    for b in enriched_blocks:
        role_of_material.setdefault(b["material_id"], b["role"])
    material_totals = validated["material_totals"]
    checklist = build_material_checklist(material_totals, role_of_material)

    layer_materials: dict[int, Counter[str]] = {}
    layer_phases: dict[int, Counter[str]] = {}
    for b in enriched_blocks:
        layer_materials.setdefault(b["y"], Counter())[b["material_id"]] += 1
        layer_phases.setdefault(b["y"], Counter())[b["phase"]] += 1
    layers = []
    for layer in validated["layers"]:
        y = layer["y"]
        phases = layer_phases.get(y, Counter())
        dominant_phase = phases.most_common(1)[0][0] if phases else "phase_structure"
        layers.append(
            {
                "y": y,
                "label": layer["label"],
                "block_count": layer["block_count"],
                "phase": dominant_phase,
                "materials": [
                    {"material_id": mid, "count": count}
                    for mid, count in sorted(layer_materials.get(y, Counter()).items())
                ],
            }
        )

    phase_blocks: dict[str, list[dict[str, Any]]] = {}
    for b in enriched_blocks:
        phase_blocks.setdefault(b["phase"], []).append(b)
    phase_titles = {
        "phase_foundation": "Foundation, terrain fill & flooring",
        "phase_structure": "Walls & structural supports",
        "phase_roof": "Roof & trim",
        "phase_details": "Windows, door, lighting & decoration",
    }
    dependencies = {
        "phase_site": [],
        "phase_terrain": ["phase_site"],
        "phase_foundation": ["phase_terrain"] if construction_mode == "terrain" else ["phase_site"],
        "phase_structure": ["phase_foundation"],
        "phase_roof": ["phase_structure"],
        "phase_details": ["phase_roof"],
    }
    construction_phases: list[dict[str, Any]] = []
    for phase_id in ("phase_foundation", "phase_structure", "phase_roof", "phase_details"):
        entries = phase_blocks.get(phase_id, [])
        if not entries:
            continue
        mats_in_phase: dict[str, int] = {}
        for b in entries:
            mats_in_phase[b["material_id"]] = mats_in_phase.get(b["material_id"], 0) + 1
        construction_phases.append(
            {
                "id": phase_id,
                "title": phase_titles[phase_id],
                "layers": sorted({b["y"] for b in entries}),
                "block_count": len(entries),
                "materials": [{"material_id": k, "count": v} for k, v in sorted(mats_in_phase.items())],
                "dependencies": dependencies.get(phase_id, []),
            }
        )

    now = now_iso()
    uncertainties = list(uncertainties or [])
    warnings = list(warnings or [])
    world_bounds = world_bounds_for(validated["origin"], validated["dimensions"], orientation)
    blueprint: dict[str, Any] = {
        "schema_version": 1,
        "blueprint_id": blueprint_id or new_id("bp"),
        "project_id": project_id,
        "source_plan_id": source_plan_id,
        "version": version,
        "status": status,
        "construction_mode": construction_mode,
        "variant": variant,
        "palette": palette,
        "dimensions": validated["dimensions"],
        "origin": validated["origin"],
        "orientation": orientation,
        "front": orientation,
        "bounds": effective_bounds,
        "world_bounds": world_bounds,
        "blocks": enriched_blocks,
        "block_count": len(enriched_blocks),
        "layers": layers,
        "material_totals": material_totals,
        "material_checklist": checklist,
        "construction_phases": construction_phases,
        "dependencies": dependencies,
        "terrain": terrain,
        "terrain_changes": terrain_changes or {"fill": [], "excavate": []},
        "protected_areas": protected_areas or [],
        "uncertainties": uncertainties,
        "warnings": warnings,
        "validation_errors": [],
        "confidence": confidence,
        "observation_status": observation_status,
        "provider_used": provider_used,
        "generation": generation,
        "approved_at": None,
        "created_at": created_at or now,
        "modified_at": now,
    }
    blueprint["design_hash"] = design_hash(
        dimensions=validated["dimensions"],
        orientation=orientation,
        origin=validated["origin"],
        blocks=enriched_blocks,
    )
    return blueprint


def generate_blueprint(
    *,
    dimensions: dict[str, int],
    palette: Iterable[Any] | None,
    origin: dict[str, int] | None = None,
    orientation: str = "south",
    bounds: dict[str, dict[str, int]] | None = None,
    variant: str = "house",
    construction_mode: str = "exact",
    style_options: dict[str, Any] | None = None,
    uncertainties: list[str] | None = None,
    warnings: list[str] | None = None,
    provider_used: str = "deterministic",
    confidence: float = 0.85,
    project_id: str | None = None,
    source_plan_id: str | None = None,
    version: int = 1,
    blueprint_id: str | None = None,
    blocks_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate a validated deterministic blueprint from dimensions, palette and style."""
    orientation = orientation.lower()
    if orientation not in ORIENTATIONS:
        raise BlueprintValidationError("orientation must be north, east, south, or west")
    palette_roles = normalize_palette(palette, variant)
    if not palette_roles:
        palette_roles = normalize_palette(["stone_bricks", "dark_oak_planks", "dark_oak_log", "dark_oak_stairs", "glass", "dark_oak_door", "lantern"], variant)
    origin = origin or {"x": 0, "y": 0, "z": 0}
    style_options = dict(style_options or {})
    if blocks_override:
        # Model-proposed voxels are untrusted input: validate them through the same pipeline.
        validated_override = validate_blueprint(dimensions=dimensions, blocks=blocks_override, origin=origin, orientation=orientation)
        blocks = [
            {
                **b,
                "role": b.get("role", "wall"),
            }
            for b in validated_override["blocks"]
        ]
    else:
        blocks = generate_blocks(dimensions=dimensions, palette=palette_roles, variant=variant, style_options=style_options)
    notes = [
        "Geometry is generated deterministically from the requested dimensions, palette, front direction and style. Hidden sides or interiors of a reference image are inferred, not measured.",
    ]
    notes.extend(uncertainties or [])
    generation = {
        "kind": "deterministic",
        "dimensions": dict(dimensions),
        "variant": variant,
        "palette": palette_roles,
        "orientation": orientation,
        "origin": origin,
        "bounds": bounds,
        "style_options": style_options,
        "construction_mode": construction_mode if construction_mode in ("exact", "terrain") else "exact",
        "terrain": None,
    }
    blueprint = finalize_blueprint(
        blocks=blocks,
        dimensions=dimensions,
        origin=origin,
        orientation=orientation,
        bounds=bounds,
        palette=palette_roles,
        variant=variant,
        construction_mode=generation["construction_mode"],
        generation=generation,
        uncertainties=notes,
        warnings=warnings,
        provider_used=provider_used,
        confidence=confidence,
        project_id=project_id,
        source_plan_id=source_plan_id,
        version=version,
        blueprint_id=blueprint_id,
    )
    return blueprint


# --------------------------------------------------------------------------- terrain


def validate_observations(raw: Any) -> list[dict[str, Any]]:
    """Validate guided terrain observations. Unknown cells never count as known."""
    if not isinstance(raw, list):
        raise BlueprintValidationError("observations must be a list of cells")
    if len(raw) > MAX_OBSERVATIONS:
        raise BlueprintValidationError(f"observations exceed the limit of {MAX_OBSERVATIONS} cells")
    cleaned: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BlueprintValidationError(f"observation {index} must be an object")
        x, z = item.get("x"), item.get("z")
        if isinstance(x, bool) or not isinstance(x, int) or isinstance(z, bool) or not isinstance(z, int):
            raise BlueprintValidationError(f"observation {index} x and z must be integers")
        if not (-30_000_000 <= x <= 30_000_000 and -30_000_000 <= z <= 30_000_000):
            raise BlueprintValidationError(f"observation {index} is outside Minecraft world limits")
        status = str(item.get("status") or "unknown").lower()
        if status not in OBSERVATION_STATUSES:
            raise BlueprintValidationError(f"observation {index} status must be confirmed, estimated, or unknown")
        elevation = item.get("elevation")
        if status != "unknown":
            if isinstance(elevation, bool) or not isinstance(elevation, int) or not (-64 <= elevation <= 320):
                raise BlueprintValidationError(f"observation {index} elevation must be an integer between -64 and 320")
        else:
            if elevation is not None and (isinstance(elevation, bool) or not isinstance(elevation, int)):
                raise BlueprintValidationError(f"observation {index} elevation must be an integer or null")
            elevation = None
        confidence = item.get("confidence", 1.0 if status == "confirmed" else (0.5 if status == "estimated" else 0.0))
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= float(confidence) <= 1:
            raise BlueprintValidationError(f"observation {index} confidence must be between 0 and 1")
        key = (x, z)
        if key in seen:
            raise BlueprintValidationError(f"duplicate observation cell: {x},{z}")
        seen.add(key)
        cleaned.append(
            {
                "x": x,
                "z": z,
                "elevation": elevation,
                "surface": str(item.get("surface") or "unknown")[:40],
                "status": status,
                "confidence": float(confidence),
                "source": str(item.get("source") or "guided-survey")[:40],
                "needs_inspection": bool(item.get("needs_inspection", status != "confirmed")),
            }
        )
    return cleaned


def validate_protected_areas(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BlueprintValidationError("protected_areas must be a list")
    if len(raw) > 500:
        raise BlueprintValidationError("protected_areas exceeds the limit of 500 entries")
    cleaned: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise BlueprintValidationError(f"protected area {index} must be an object")
        label = str(item.get("label") or item.get("name") or "Protected area")[:60]
        if all(axis in item for axis in ("x", "z")):
            x, z = item.get("x"), item.get("z")
            if isinstance(x, bool) or not isinstance(x, int) or isinstance(z, bool) or not isinstance(z, int):
                raise BlueprintValidationError(f"protected area {index} x and z must be integers")
            cleaned.append({"x": x, "z": z, "label": label})
            continue
        if all(axis in item for axis in ("x_min", "x_max", "z_min", "z_max")):
            values = [item.get(k) for k in ("x_min", "x_max", "z_min", "z_max")]
            if any(isinstance(v, bool) or not isinstance(v, int) for v in values):
                raise BlueprintValidationError(f"protected area {index} bounds must be integers")
            x_min, x_max, z_min, z_max = sorted((values[0], values[1]))[0], sorted((values[0], values[1]))[1], sorted((values[2], values[3]))[0], sorted((values[2], values[3]))[1]
            if (x_max - x_min + 1) * (z_max - z_min + 1) > 10_000:
                raise BlueprintValidationError(f"protected area {index} is too large (max 10000 cells)")
            cleaned.append({"x_min": x_min, "x_max": x_max, "z_min": z_min, "z_max": z_max, "label": label})
            continue
        raise BlueprintValidationError(f"protected area {index} needs x/z or x_min/x_max/z_min/z_max")
    return cleaned


def protected_cells(areas: list[dict[str, Any]]) -> dict[tuple[int, int], str]:
    cells: dict[tuple[int, int], str] = {}
    for area in areas or []:
        if "x" in area and "z" in area:
            cells[(int(area["x"]), int(area["z"]))] = area.get("label", "Protected area")
        else:
            for x in range(int(area["x_min"]), int(area["x_max"]) + 1):
                for z in range(int(area["z_min"]), int(area["z_max"]) + 1):
                    cells[(x, z)] = area.get("label", "Protected area")
    return cells


def survey_summary(observations: list[dict[str, Any]], protected_areas: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    counts = Counter(o["status"] for o in observations)
    elevations = [o["elevation"] for o in observations if o.get("elevation") is not None and o["status"] != "unknown"]
    return {
        "cells": len(observations),
        "confirmed": counts.get("confirmed", 0),
        "estimated": counts.get("estimated", 0),
        "unknown": counts.get("unknown", 0),
        "complete": bool(observations) and counts.get("confirmed", 0) + counts.get("estimated", 0) == len(observations) and counts.get("unknown", 0) == 0,
        "min_elevation": min(elevations) if elevations else None,
        "max_elevation": max(elevations) if elevations else None,
        "protected_cells": len(protected_cells(protected_areas or [])),
    }


def _footprint_world_cells(origin: dict[str, int], dimensions: dict[str, int], orientation: str) -> list[tuple[int, int, int, int]]:
    """Return (local_x, local_z, world_x, world_z) for every footprint column."""
    cells: list[tuple[int, int, int, int]] = []
    for x in range(dimensions["width"]):
        for z in range(dimensions["depth"]):
            world = transform_block_to_world(
                {"x": x, "y": 0, "z": z},
                origin=origin,
                dimensions=dimensions,
                orientation=orientation,
            )
            cells.append((x, z, world["x"], world["z"]))
    return cells


def evaluate_footprints(
    *,
    observations: list[dict[str, Any]],
    protected_areas: list[dict[str, Any]] | None,
    requested_width: int,
    requested_depth: int,
    orientation: str = "south",
    center: dict[str, int] | None = None,
    max_slope: int = 4,
    limit: int = 8,
) -> dict[str, Any]:
    """Score candidate world-aligned footprints against observed terrain cells."""
    if orientation not in ORIENTATIONS:
        raise BlueprintValidationError("orientation must be north, east, south, or west")
    if not isinstance(requested_width, int) or not isinstance(requested_depth, int) or requested_width < 1 or requested_depth < 1:
        raise BlueprintValidationError("requested_width and requested_depth must be positive integers")
    if requested_width > MAX_WIDTH or requested_depth > MAX_DEPTH:
        raise BlueprintValidationError(f"requested footprint must be at most {MAX_WIDTH}×{MAX_DEPTH}")
    obs = {(o["x"], o["z"]): o for o in observations}
    protected = protected_cells(protected_areas or [])
    blocking_surfaces = {"water", "lava", "tree", "building", "cliff", "lava_pool"}
    # World spans for the requested LOCAL blueprint dimensions under the orientation.
    if orientation in ("east", "west"):
        span_x, span_z = requested_depth, requested_width
    else:
        span_x, span_z = requested_width, requested_depth
    candidates: list[dict[str, Any]] = []
    if not obs:
        return {"requested": {"width": requested_width, "depth": requested_depth}, "candidates": [], "feasible": False, "reasons": ["The terrain survey is empty. Survey the build area first."]}
    anchors = sorted(obs.keys(), key=lambda p: ((p[0] - center["x"]) ** 2 + (p[1] - center["z"]) ** 2) if center else (p[1], p[0]))[:60]
    seen_origins: set[tuple[int, int]] = set()
    for ax, az in anchors:
        # Try anchoring this observed cell as the min corner, plus centered placement around it.
        origins: list[tuple[int, int]] = [(ax, az)]
        if center:
            origins.append((ax - span_x // 2, az - span_z // 2))
        for wx, wz in origins:
            if (wx, wz) in seen_origins:
                continue
            seen_origins.add((wx, wz))
            cells = [(x, z) for z in range(wz, wz + span_z) for x in range(wx, wx + span_x)]
            if len(cells) > 5000:
                continue
            protected_hits = [protected[c] for c in cells if c in protected]
            if protected_hits:
                continue
            unknown = 0
            estimated = 0
            elevations: list[int] = []
            obstacles: list[dict[str, Any]] = []
            missing = 0
            for c in cells:
                o = obs.get(c)
                if o is None:
                    missing += 1
                    unknown += 1
                    continue
                if o["status"] == "unknown" or o.get("elevation") is None:
                    unknown += 1
                    continue
                if o["status"] == "estimated":
                    estimated += 1
                elevations.append(int(o["elevation"]))
                if str(o.get("surface", "")).lower() in blocking_surfaces:
                    obstacles.append({"x": c[0], "z": c[1], "surface": o["surface"]})
            slope = (max(elevations) - min(elevations)) if elevations else 0
            reasons: list[str] = []
            if missing:
                reasons.append(f"{missing} footprint cell(s) were not observed")
            if unknown and not missing:
                reasons.append(f"{unknown} footprint cell(s) have unknown elevation")
            if obstacles:
                reasons.append(f"{len(obstacles)} obstacle cell(s): " + ", ".join(sorted({o['surface'] for o in obstacles})))
            if elevations and slope > max_slope:
                reasons.append(f"terrain slope {slope} exceeds the allowed {max_slope} blocks")
            feasible = not reasons
            distance = 0
            if center:
                distance = abs(wx - center["x"]) + abs(wz - center["z"])
            score = (0 if feasible else 1000) + unknown * 40 + len(obstacles) * 30 + slope * 2 + estimated * 3 + distance
            candidates.append(
                {
                    "origin": {"x": wx, "y": min(elevations) if elevations else 0, "z": wz},
                    "world_bounds": {
                        "x": {"min": wx, "max": wx + span_x - 1},
                        "z": {"min": wz, "max": wz + span_z - 1},
                    },
                    "local_dimensions": {"width": requested_width, "depth": requested_depth},
                    "orientation": orientation,
                    "slope": slope,
                    "min_elevation": min(elevations) if elevations else None,
                    "max_elevation": max(elevations) if elevations else None,
                    "unknown_cells": unknown,
                    "missing_cells": missing,
                    "estimated_cells": estimated,
                    "obstacles": obstacles,
                    "protected_cells_avoided": len(protected),
                    "feasible": feasible,
                    "reasons": reasons,
                    "score": score,
                }
            )
        if len(candidates) >= 120:
            break
    candidates.sort(key=lambda c: c["score"])
    feasible = [c for c in candidates if c["feasible"]]
    reasons: list[str] = []
    if not feasible:
        if not protected:
            pass
        reasons.append(
            f"No fully observed, obstacle-free {span_x}×{span_z} world footprint was found within the observed cells. "
            "Survey more cells around the location, choose a smaller footprint, or mark fewer cells as unknown."
        )
        if protected:
            reasons.append("Protected cells are never used by a proposed footprint.")
    return {
        "requested": {"width": requested_width, "depth": requested_depth, "orientation": orientation},
        "candidates": candidates[:limit],
        "feasible": bool(feasible),
        "recommended": feasible[0] if feasible else (candidates[0] if candidates else None),
        "reasons": reasons,
    }


def adapt_blueprint_to_terrain(
    base: dict[str, Any],
    *,
    survey: dict[str, Any],
    version: int = 1,
    source_plan_id: str | None = None,
    footprint_origin: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Adapt a blueprint to observed terrain with stepped foundations and recorded changes."""
    dimensions = dict(base["dimensions"])
    orientation = base["orientation"]
    origin = dict(base["origin"])
    if footprint_origin:
        fx, fz = footprint_origin.get("x"), footprint_origin.get("z")
        if isinstance(fx, bool) or not isinstance(fx, int) or isinstance(fz, bool) or not isinstance(fz, int):
            raise BlueprintValidationError("footprint_origin needs integer x and z")
        origin["x"], origin["z"] = fx, fz
    observations = validate_observations(survey.get("observations", []))
    if not observations:
        raise BlueprintValidationError("Terrain-Adaptive Mode needs terrain observations before it can adapt a blueprint.")
    protected_areas = validate_protected_areas(survey.get("protected_areas", []))
    protected = protected_cells(protected_areas)
    obs = {(o["x"], o["z"]): o for o in observations}
    max_cut = int(survey.get("max_cut", 0) or 0)
    max_fill = survey.get("max_fill")
    max_fill = int(max_fill) if max_fill is not None else None
    floor_offset = int(survey.get("floor_offset", 1))
    if floor_offset < 0 or floor_offset > 4:
        raise BlueprintValidationError("floor_offset must be between 0 and 4")
    strategy = str(survey.get("strategy") or "stepped_fill")
    if strategy not in TERRAIN_STRATEGIES:
        raise BlueprintValidationError("strategy must be stepped_fill or support_pillars")

    footprint = _footprint_world_cells(origin, dimensions, orientation)
    protected_hits = [protected[(wx, wz)] for _lx, _lz, wx, wz in footprint if (wx, wz) in protected]
    if protected_hits:
        raise BlueprintValidationError(
            "The footprint overlaps protected terrain (" + ", ".join(sorted(set(protected_hits))[:4]) + "). Move the footprint or remove the protection."
        )

    known_elevations = [o["elevation"] for o in observations if o["elevation"] is not None and o["status"] != "unknown"]
    if not known_elevations:
        raise BlueprintValidationError("The terrain survey has no confirmed or estimated elevations. Survey at least some cells first.")
    known_sorted = sorted(known_elevations)
    fallback_elevation = known_sorted[len(known_sorted) // 2]

    ground_by_cell: dict[tuple[int, int], tuple[int, str, float]] = {}
    unknown_cells: list[dict[str, int]] = []
    estimated_cells: list[dict[str, int]] = []
    missing_cells: list[dict[str, int]] = []
    for _lx, _lz, wx, wz in footprint:
        o = obs.get((wx, wz))
        if o is None:
            missing_cells.append({"x": wx, "z": wz})
            ground_by_cell[(wx, wz)] = (fallback_elevation, "unknown", 0.35)
        elif o["status"] == "unknown" or o.get("elevation") is None:
            unknown_cells.append({"x": wx, "z": wz})
            ground_by_cell[(wx, wz)] = (fallback_elevation, "unknown", max(0.35, o.get("confidence", 0.0)))
        else:
            ground_by_cell[(wx, wz)] = (int(o["elevation"]), o["status"], float(o.get("confidence", 0.8)))
            if o["status"] == "estimated":
                estimated_cells.append({"x": wx, "z": wz})
    elevations = [v[0] for v in ground_by_cell.values()]
    min_ground, max_ground = min(elevations), max(elevations)
    floor_y = max_ground + floor_offset
    slope = max_ground - min_ground

    # Foundation fill / excavation per footprint column.
    fill_blocks: list[dict[str, Any]] = []
    excavate_cells: list[dict[str, Any]] = []
    fill_total = 0
    cut_total = 0
    foundation_mat = _role_materials(base.get("palette", []), base.get("blocks", []))["foundation"]
    support_mat = _role_materials(base.get("palette", []), base.get("blocks", []))["framing"]
    cols_x = dimensions["width"]
    cols_z = dimensions["depth"]
    for lx, lz, wx, wz in footprint:
        gy, status, conf = ground_by_cell[(wx, wz)]
        if gy >= floor_y:
            cut = gy - floor_y + 1
            cut_total += cut
            excavate_cells.append({"x": wx, "z": wz, "from_y": floor_y, "to_y": gy, "count": cut, "status": status})
            continue
        gap = floor_y - 1 - gy
        if gap <= 0:
            continue
        use_pillar = strategy == "support_pillars" and gap > 1 and not (lx % 3 == 0 and lz % 3 == 0)
        if use_pillar:
            continue
        material = support_mat if (strategy == "support_pillars" and gap > 1) else foundation_mat
        role = "support" if material == support_mat and material != foundation_mat else "foundation"
        for wy in range(gy + 1, floor_y):
            fill_blocks.append({"x": wx, "y": wy, "z": wz, "material_id": material, "role": role, "confidence": conf})
            fill_total += 1
            if fill_total > MAX_BLOCKS:
                raise BlueprintValidationError(f"Terrain adaptation exceeds {MAX_BLOCKS} blocks")
    if max_fill is not None and fill_total > max_fill:
        raise BlueprintValidationError(
            f"Terrain adaptation needs {fill_total} foundation fill blocks, above the approved limit of {max_fill}. "
            "Choose a flatter footprint, a smaller structure, support_pillars, or raise the fill limit."
        )
    if cut_total > max_cut:
        raise BlueprintValidationError(
            f"Terrain adaptation needs {cut_total} excavated blocks, above the approved limit of {max_cut}. "
            "Raise the floor offset (less excavation), choose a flatter footprint, or approve more excavation."
        )

    shift = floor_y - min_ground
    new_height = shift + int(dimensions["height"])
    if new_height > MAX_HEIGHT:
        raise BlueprintValidationError(
            f"Terrain adaptation needs a height of {new_height} blocks (limit {MAX_HEIGHT}). Reduce the slope, use support_pillars, or choose a flatter location."
        )

    # Shift structure blocks up and add fill blocks in new local coordinates.
    raw_blocks: list[dict[str, Any]] = []
    for b in base["blocks"]:
        raw_blocks.append(
            {
                "x": b["x"],
                "y": b["y"] + shift,
                "z": b["z"],
                "material_id": b["material_id"],
                "role": b.get("role", "wall"),
                "confidence": b.get("confidence", 1.0),
            }
        )
    for fb in fill_blocks:
        # Convert world (x, z) back to local coordinates for this orientation.
        lx, lz = _world_to_local(fb["x"], fb["z"], origin, dimensions, orientation)
        raw_blocks.append(
            {
                "x": lx,
                "y": fb["y"] - min_ground,
                "z": lz,
                "material_id": fb["material_id"],
                "role": fb["role"],
                "confidence": fb["confidence"],
            }
        )

    new_origin = {"x": origin["x"], "y": min_ground, "z": origin["z"]}
    new_dimensions = {"width": dimensions["width"], "height": new_height, "depth": dimensions["depth"]}

    # Recompute terrain change columns (fill grouped per column).
    fill_columns: list[dict[str, Any]] = []
    by_col: dict[tuple[int, int], dict[str, Any]] = {}
    for fb in fill_blocks:
        key = (fb["x"], fb["z"])
        entry = by_col.setdefault(key, {"x": fb["x"], "z": fb["z"], "from_y": fb["y"], "to_y": fb["y"], "count": 0})
        entry["to_y"] = max(entry["to_y"], fb["y"])
        entry["from_y"] = min(entry["from_y"], fb["y"])
        entry["count"] += 1
    fill_columns = list(by_col.values())
    terrain_changes = {
        "fill": fill_columns,
        "excavate": [{"x": c["x"], "z": c["z"], "from_y": c["from_y"], "to_y": c["to_y"], "count": c["count"]} for c in excavate_cells],
        "fill_blocks": fill_total,
        "excavate_blocks": cut_total,
    }
    terrain_info = {
        "survey_summary": survey_summary(observations, protected_areas),
        "footprint": [{"x": wx, "z": wz} for _lx, _lz, wx, wz in footprint],
        "floor_y": floor_y,
        "min_ground": min_ground,
        "max_ground": max_ground,
        "slope": slope,
        "strategy": strategy,
        "floor_offset": floor_offset,
        "max_cut": max_cut,
        "max_fill": max_fill,
        "fill_blocks": fill_total,
        "excavate_blocks": cut_total,
        "fill_columns": fill_columns[:400],
        "excavate_cells": excavate_cells[:400],
        "unknown_cells": unknown_cells[:400],
        "missing_cells": missing_cells[:400],
        "estimated_cells": estimated_cells[:400],
        "protected_areas": protected_areas,
        "ground_map": [
            {
                "x": wx,
                "z": wz,
                "elevation": ground_by_cell[(wx, wz)][0],
                "status": ground_by_cell[(wx, wz)][1],
                "confidence": ground_by_cell[(wx, wz)][2],
            }
            for _lx, _lz, wx, wz in footprint
        ],
        "needs_inspection": bool(unknown_cells or missing_cells),
    }

    palette_roles = base.get("palette") or normalize_palette([foundation_mat, support_mat], base.get("variant", "house"))
    generation = {
        **dict(base.get("generation") or {}),
        "kind": "deterministic+terrain",
        "variant": base.get("variant", "house"),
        "palette": palette_roles,
        "orientation": orientation,
        "origin": {"x": new_origin["x"], "y": base["origin"]["y"], "z": new_origin["z"]},
        "style_options": dict((base.get("generation") or {}).get("style_options") or {}),
        "construction_mode": "terrain",
        "terrain": {
            "observations": observations,
            "protected_areas": protected_areas,
            "footprint_origin": {"x": origin["x"], "z": origin["z"]},
            "max_cut": max_cut,
            "max_fill": max_fill,
            "floor_offset": floor_offset,
            "strategy": strategy,
        },
    }
    uncertainties = list(base.get("uncertainties") or [])
    warnings = list(base.get("warnings") or [])
    if unknown_cells or missing_cells:
        warnings.append(
            f"{len(unknown_cells) + len(missing_cells)} footprint cell(s) had unknown or missing terrain observations; their foundation heights are estimated until inspected."
        )
    if estimated_cells:
        warnings.append(f"{len(estimated_cells)} footprint cell(s) use estimated terrain elevations.")
    if fill_total:
        warnings.append(f"Terrain adaptation adds {fill_total} foundation fill block(s) below the floor layer.")
    if cut_total:
        warnings.append(f"Terrain adaptation records {cut_total} block(s) of excavation; excavation is never automatic and needs its own approval.")
    if strategy == "support_pillars":
        warnings.append("Support-pillar strategy leaves air gaps under raised floor cells outside pillar positions.")

    avg_conf = sum(v[2] for v in ground_by_cell.values()) / max(1, len(ground_by_cell))
    base_conf = float(base.get("confidence", 0.85))
    cell_count = max(1, len(ground_by_cell))
    unknown_ratio = (len(unknown_cells) + len(missing_cells)) / cell_count
    estimated_ratio = len(estimated_cells) / cell_count
    # Uncertain terrain must lower confidence instead of leaving it unchanged.
    terrain_conf = base_conf * max(0.25, min(1.0, avg_conf) - 0.3 * unknown_ratio - 0.1 * estimated_ratio)
    observation_status = "unknown" if (unknown_cells or missing_cells) else ("estimated" if estimated_cells else "confirmed")
    return finalize_blueprint(
        blocks=raw_blocks,
        dimensions=new_dimensions,
        origin=new_origin,
        orientation=orientation,
        bounds=None,
        palette=palette_roles,
        variant=base.get("variant", "house"),
        construction_mode="terrain",
        generation=generation,
        uncertainties=uncertainties,
        warnings=warnings,
        terrain=terrain_info,
        terrain_changes=terrain_changes,
        protected_areas=protected_areas,
        confidence=round(max(0.2, min(base_conf, terrain_conf)), 3),
        observation_status=observation_status,
        provider_used=base.get("provider_used", "deterministic"),
        project_id=base.get("project_id"),
        source_plan_id=source_plan_id or base.get("source_plan_id"),
        version=version,
    )


def _world_to_local(wx: int, wz: int, origin: dict[str, int], dimensions: dict[str, int], orientation: str) -> tuple[int, int]:
    dx, dz = wx - origin["x"], wz - origin["z"]
    if orientation == "south":
        return dx, dz
    if orientation == "north":
        return dimensions["width"] - 1 - dx, dimensions["depth"] - 1 - dz
    if orientation == "east":
        return dimensions["width"] - 1 - dz, dx
    return dz, dimensions["depth"] - 1 - dx


# --------------------------------------------------------------------------- regeneration / edits


def blueprint_from_generation(
    generation: dict[str, Any],
    *,
    version: int = 1,
    source_plan_id: str | None = None,
    project_id: str | None = None,
    uncertainties: list[str] | None = None,
    provider_used: str | None = None,
) -> dict[str, Any]:
    """Rebuild a blueprint snapshot from its stored generation options."""
    dimensions = dict(generation.get("dimensions") or {})
    if not dimensions:
        raise BlueprintValidationError("Stored generation options have no dimensions")
    palette = generation.get("palette") or []
    variant = generation.get("variant", "house")
    orientation = generation.get("orientation", "south")
    origin = generation.get("origin") or {"x": 0, "y": 0, "z": 0}
    bounds = generation.get("bounds")
    construction_mode = generation.get("construction_mode", "exact")
    style_options = dict(generation.get("style_options") or {})
    base = generate_blueprint(
        dimensions=dimensions,
        palette=palette,
        origin=origin,
        orientation=orientation,
        bounds=bounds,
        variant=variant,
        construction_mode=construction_mode if construction_mode in ("exact", "terrain") else "exact",
        style_options=style_options,
        uncertainties=uncertainties,
        provider_used=provider_used or "deterministic",
        project_id=project_id,
        source_plan_id=source_plan_id,
        version=version,
    )
    terrain = generation.get("terrain")
    if construction_mode == "terrain" and terrain:
        base["generation"]["dimensions"] = dimensions
        return adapt_blueprint_to_terrain(
            base,
            survey=terrain,
            version=version,
            source_plan_id=source_plan_id,
        )
    base["generation"]["dimensions"] = dimensions
    return base


def regenerate_blueprint(
    blueprint: dict[str, Any],
    *,
    scope: str = "all",
    layer: int | None = None,
    section: str | None = None,
    palette: Iterable[Any] | None = None,
    orientation: str | None = None,
    dimensions: dict[str, int] | None = None,
    roof_style: str | None = None,
    version: int = 1,
    source_plan_id: str | None = None,
) -> dict[str, Any]:
    """Regenerate all or part of a blueprint and return a new validated snapshot."""
    scope = scope.lower()
    if scope not in {"all", "layer", "section", "palette", "roof", "foundation"}:
        raise BlueprintValidationError("scope must be all, layer, section, palette, roof, or foundation")
    generation = dict(blueprint.get("generation") or {})
    base_dimensions = dict(generation.get("dimensions") or blueprint["dimensions"])
    new_palette = normalize_palette(palette, generation.get("variant", "house")) if palette is not None else list(generation.get("palette") or blueprint.get("palette") or [])
    new_orientation = (orientation or generation.get("orientation") or blueprint["orientation"]).lower()
    new_dimensions = dict(dimensions or base_dimensions)
    style_options = dict(generation.get("style_options") or {})
    if roof_style:
        if roof_style not in ROOF_STYLES:
            raise BlueprintValidationError("roof_style must be stepped or flat")
        style_options["roof_style"] = roof_style
    terrain = generation.get("terrain")
    generation = {
        **generation,
        "dimensions": new_dimensions,
        "palette": new_palette,
        "orientation": new_orientation,
        "style_options": style_options,
        "construction_mode": "terrain" if terrain else ("terrain" if generation.get("construction_mode") == "terrain" else "exact"),
    }
    if scope == "foundation" and terrain is not None:
        terrain = {**terrain, "strategy": terrain.get("strategy", "stepped_fill")}
        generation["terrain"] = terrain
    fresh = blueprint_from_generation(
        generation,
        version=version,
        source_plan_id=source_plan_id or blueprint.get("source_plan_id"),
        project_id=blueprint.get("project_id"),
        provider_used=blueprint.get("provider_used"),
    )
    if scope in ("all", "palette", "roof", "foundation") or (scope == "section" and not section):
        replaced = fresh
    else:
        # Replace only one layer or one construction phase, keeping the rest of the voxels.
        keep = []
        selector_phase = None
        if scope == "section":
            selector_phase = {
                "foundation": "phase_foundation",
                "structure": "phase_structure",
                "walls": "phase_structure",
                "roof": "phase_roof",
                "details": "phase_details",
                "decoration": "phase_details",
            }.get(str(section or "").lower())
            if selector_phase is None:
                raise BlueprintValidationError("section must be foundation, structure, walls, roof, or details")
        if scope == "layer":
            if layer is None or isinstance(layer, bool) or not isinstance(layer, int):
                raise BlueprintValidationError("layer must be an integer")
            if layer < 0 or layer >= fresh["dimensions"]["height"]:
                raise BlueprintValidationError("layer is outside the blueprint height")
            keep = [b for b in blueprint.get("blocks", []) if int(b["y"]) != layer]
            replace_blocks = [b for b in fresh["blocks"] if int(b["y"]) == layer]
        else:
            keep = [b for b in blueprint.get("blocks", []) if b.get("phase") != selector_phase]
            replace_blocks = [b for b in fresh["blocks"] if b.get("phase") == selector_phase]
        # Blocks in the kept region keep their existing material when the palette is unchanged.
        merged = [
            {
                "x": b["x"],
                "y": b["y"],
                "z": b["z"],
                "material_id": b["material_id"],
                "role": b.get("role", "wall"),
                **({"confidence": b["confidence"]} if "confidence" in b else {}),
            }
            for b in keep
        ]
        for b in replace_blocks:
            merged.append({"x": b["x"], "y": b["y"], "z": b["z"], "material_id": b["material_id"], "role": b.get("role", "wall"), "confidence": b.get("confidence", 1.0)})
        # When palette/orientation changed but only one part is replaced, keep the existing dims.
        dims = blueprint["dimensions"] if scope in ("layer", "section") and not dimensions else fresh["dimensions"]
        origin = blueprint["origin"] if scope in ("layer", "section") and not dimensions and not orientation else fresh["origin"]
        bounds = blueprint.get("bounds") if scope in ("layer", "section") and not dimensions and not orientation else fresh.get("bounds")
        replaced = finalize_blueprint(
            blocks=merged,
            dimensions=dims,
            origin=origin,
            orientation=new_orientation if orientation else blueprint["orientation"],
            bounds=bounds,
            palette=new_palette,
            variant=blueprint.get("variant", "house"),
            construction_mode=blueprint.get("construction_mode", "exact"),
            generation=generation,
            uncertainties=blueprint.get("uncertainties"),
            warnings=blueprint.get("warnings"),
            terrain=blueprint.get("terrain"),
            terrain_changes=blueprint.get("terrain_changes"),
            protected_areas=blueprint.get("protected_areas"),
            confidence=blueprint.get("confidence", 0.85),
            observation_status=blueprint.get("observation_status", "known"),
            provider_used=blueprint.get("provider_used", "deterministic"),
            project_id=blueprint.get("project_id"),
            source_plan_id=source_plan_id or blueprint.get("source_plan_id"),
            version=version,
        )
    replaced["generation"]["dimensions"] = fresh["generation"].get("dimensions") or fresh["dimensions"]
    replaced["version"] = version
    replaced["regenerated_scope"] = scope
    return replaced


def edit_blueprint(
    blueprint: dict[str, Any],
    *,
    add_blocks: list[dict[str, Any]] | None = None,
    remove_blocks: list[dict[str, Any]] | None = None,
    set_blocks: list[dict[str, Any]] | None = None,
    replace_material: dict[str, str] | None = None,
    palette_substitutions: dict[str, str] | None = None,
    dimensions: dict[str, int] | None = None,
    orientation: str | None = None,
    palette: Iterable[Any] | None = None,
    version: int = 1,
    source_plan_id: str | None = None,
) -> dict[str, Any]:
    """Apply voxel edits and produce a new validated blueprint snapshot."""
    # Geometry-affecting edits rebuild the deterministic shell first.
    if dimensions is not None or orientation is not None or palette is not None:
        base = regenerate_blueprint(
            blueprint,
            scope="all",
            dimensions=dimensions,
            orientation=orientation,
            palette=palette,
            version=version,
            source_plan_id=source_plan_id,
        )
    else:
        base = json.loads(json.dumps(blueprint))
        base.pop("approved_at", None)
        base["status"] = "validated"

    blocks: dict[tuple[int, int, int], dict[str, Any]] = {}
    for b in base["blocks"]:
        blocks[(int(b["x"]), int(b["y"]), int(b["z"]))] = {
            "x": int(b["x"]),
            "y": int(b["y"]),
            "z": int(b["z"]),
            "material_id": b["material_id"],
            "role": b.get("role", "wall"),
            "confidence": b.get("confidence", 1.0),
        }

    if replace_material:
        mapping = {str(k).replace("minecraft:", ""): str(v).replace("minecraft:", "") for k, v in replace_material.items()}
        for material_id in mapping.values():
            if material_id not in CATALOG:
                raise BlueprintValidationError(f"unsupported replacement material: {material_id!r}")
        for block in blocks.values():
            new_mat = mapping.get(block["material_id"])
            if new_mat:
                block["material_id"] = new_mat
    if palette_substitutions:
        mapping = {str(k).replace("minecraft:", ""): str(v).replace("minecraft:", "") for k, v in palette_substitutions.items()}
        for material_id in mapping.values():
            if material_id not in CATALOG:
                raise BlueprintValidationError(f"unsupported palette material: {material_id!r}")
        for block in blocks.values():
            new_mat = mapping.get(block["material_id"])
            if new_mat:
                block["material_id"] = new_mat

    def coords(raw: dict[str, Any]) -> tuple[int, int, int]:
        if not isinstance(raw, dict):
            raise BlueprintValidationError("block edit must be an object")
        vals = []
        for axis in ("x", "y", "z"):
            v = raw.get(axis)
            if isinstance(v, bool) or not isinstance(v, int):
                raise BlueprintValidationError(f"block edit {axis} must be an integer")
            vals.append(v)
        return vals[0], vals[1], vals[2]

    for raw in remove_blocks or []:
        key = coords(raw)
        if key not in blocks:
            raise BlueprintValidationError(f"cannot remove: no block at {key[0]},{key[1]},{key[2]}")
        del blocks[key]
    for raw in add_blocks or []:
        key = coords(raw)
        material = str(raw.get("material_id") or "").replace("minecraft:", "")
        if material not in CATALOG:
            raise BlueprintValidationError(f"unsupported material: {material!r}")
        if key in blocks:
            raise BlueprintValidationError(f"cannot add: a block already exists at {key[0]},{key[1]},{key[2]}")
        role = str(raw.get("role") or "wall")
        blocks[key] = {"x": key[0], "y": key[1], "z": key[2], "material_id": material, "role": role, "confidence": 1.0}
    for raw in set_blocks or []:
        key = coords(raw)
        if key not in blocks:
            raise BlueprintValidationError(f"cannot replace: no block at {key[0]},{key[1]},{key[2]}")
        material = str(raw.get("material_id") or "").replace("minecraft:", "")
        if material not in CATALOG:
            raise BlueprintValidationError(f"unsupported material: {material!r}")
        blocks[key]["material_id"] = material
        if raw.get("role"):
            blocks[key]["role"] = str(raw["role"])

    if not blocks:
        raise BlueprintValidationError("edited blueprint must contain at least one block")

    # Update palette entries for any material that was substituted.
    palette_roles = [dict(p) for p in (base.get("palette") or [])]
    for entry in palette_roles:
        for change in (replace_material or {}, palette_substitutions or {}):
            old = change.get(entry["material_id"]) or change.get("minecraft:" + entry["material_id"])
            if old:
                entry["material_id"] = str(old).replace("minecraft:", "")

    generation = dict(base.get("generation") or {})
    generation["palette"] = palette_roles
    if dimensions is not None:
        generation["dimensions"] = base["dimensions"]
    if orientation is not None:
        generation["orientation"] = base["orientation"]
    new = finalize_blueprint(
        blocks=list(blocks.values()),
        dimensions=base["dimensions"],
        origin=base["origin"],
        orientation=base["orientation"],
        bounds=base.get("bounds"),
        palette=palette_roles,
        variant=base.get("variant", "house"),
        construction_mode=base.get("construction_mode", "exact"),
        generation=generation,
        uncertainties=base.get("uncertainties"),
        warnings=base.get("warnings"),
        terrain=base.get("terrain"),
        terrain_changes=base.get("terrain_changes"),
        protected_areas=base.get("protected_areas"),
        confidence=base.get("confidence", 0.85),
        observation_status=base.get("observation_status", "known"),
        provider_used=base.get("provider_used", "deterministic"),
        project_id=blueprint.get("project_id"),
        source_plan_id=source_plan_id or blueprint.get("source_plan_id"),
        version=version,
        created_at=blueprint.get("created_at"),
    )
    return new


# --------------------------------------------------------------------------- AI proposal


BLUEPRINT_SYSTEM_PROMPT = (
    "You design Minecraft structures. Reply with ONE JSON object only, no prose. "
    "Schema: {\"variant\": one of japanese|castle|cabin|modern|house, "
    "\"roof\": one of stepped|flat, \"detail\": one of simple|balanced|detailed, "
    "\"palette\": array of up to 9 Minecraft block ids from the supplied catalog, "
    "\"uncertainties\": array of short strings (max 8), \"confidence\": number 0..1, "
    "\"blocks\": optional array of {x,y,z,material_id,role} inside the given dimensions}. "
    "If you return blocks they must be valid integer voxel coordinates, use only catalog ids, "
    "and must not duplicate positions. Never exceed the given dimensions."
)


def proposal_prompt(*, prompt: str, dimensions: dict[str, int], canonical_palette: list[str], extra: str = "") -> str:
    return (
        "Structure request: " + (prompt or "house")[:1500] + "\n"
        f"Dimensions (block counts): width={dimensions['width']}, depth={dimensions['depth']}, height={dimensions['height']}. "
        "Local x is 0..width-1, z is 0..depth-1, y is 0..height-1. The front facade is the z=depth-1 face.\n"
        "Preferred palette: " + ", ".join(canonical_palette[:9]) + "\n"
        "Allowed catalog ids: " + ", ".join(sorted(CATALOG.keys())) + "\n"
        + (extra[:600] if extra else "")
    )


def validate_proposal(raw: Any, *, dimensions: dict[str, int]) -> dict[str, Any]:
    """Validate the structured AI proposal. Model output is untrusted input."""
    if not isinstance(raw, dict):
        raise BlueprintValidationError("AI proposal must be a JSON object")
    variant = str(raw.get("variant") or "house").lower()
    if variant not in {"japanese", "castle", "cabin", "modern", "house"}:
        variant = "house"
    roof = str(raw.get("roof") or "stepped").lower()
    if roof not in ROOF_STYLES:
        roof = "stepped"
    detail = str(raw.get("detail") or "balanced").lower()
    if detail not in ("simple", "balanced", "detailed"):
        detail = "balanced"
    palette: list[str] = []
    for item in (raw.get("palette") or [])[:9]:
        if isinstance(item, str):
            mid = item.replace("minecraft:", "").strip()
            if mid in CATALOG and mid not in palette:
                palette.append(mid)
    uncertainties = [str(x)[:200] for x in (raw.get("uncertainties") or [])[:8] if isinstance(x, (str, int, float))]
    confidence = raw.get("confidence", 0.6)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        confidence = 0.6
    confidence = max(0.0, min(1.0, float(confidence)))
    blocks: list[dict[str, Any]] = []
    if raw.get("blocks") is not None:
        if not isinstance(raw["blocks"], list):
            raise BlueprintValidationError("AI proposal blocks must be a list")
        validated = validate_blueprint(dimensions=dimensions, blocks=raw["blocks"][:MAX_BLOCKS], orientation="south", require_non_empty=False)
        if validated["block_count"] > 0 and len(validated["blocks"]) != len(raw["blocks"]):
            raise BlueprintValidationError("AI proposal contained duplicate or invalid block positions")
        for b in validated["blocks"]:
            blocks.append({**b, "role": b.get("role", "wall")})
    return {
        "variant": variant,
        "roof_style": roof,
        "detail": detail,
        "palette": palette,
        "uncertainties": uncertainties,
        "confidence": confidence,
        "blocks": blocks,
    }


def propose_with_provider(provider_registry, *, prompt: str, dimensions: dict[str, int], palette: list[str], images: list[tuple[bytes, str]] | None = None, extra: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
    """Ask the configured provider for a structured geometry proposal (mocked in tests)."""
    if provider_registry is None:
        raise BlueprintValidationError("No AI provider registry is configured")
    provider = provider_registry.get_provider()
    messages = [{"role": "user", "content": proposal_prompt(prompt=prompt, dimensions=dimensions, canonical_palette=palette, extra=extra)}]
    raw, result = provider_registry.complete_json(
        messages,
        system=BLUEPRINT_SYSTEM_PROMPT,
        images=images,
        max_tokens=1400,
    )
    proposal = validate_proposal(raw, dimensions=dimensions)
    meta = {"provider": getattr(result, "provider", provider.name), "model": getattr(result, "model", provider.model), "latency_ms": getattr(result, "latency_ms", 0)}
    return proposal, meta
