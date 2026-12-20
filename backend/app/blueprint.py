"""Deterministic validation and accounting for Minecraft voxel blueprints.

This module does not generate blocks or control Minecraft. It validates a proposed
local-coordinate voxel list before it can be previewed or approved.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from .materials import CATALOG

MAX_WIDTH = 41
MAX_DEPTH = 41
MAX_HEIGHT = 40
MAX_BLOCKS = 50_000
ORIENTATIONS = {"north", "east", "south", "west"}


class BlueprintValidationError(ValueError):
    """Raised when a blueprint cannot be safely accepted."""


def validate_blueprint(
    *,
    dimensions: dict[str, Any],
    blocks: Iterable[dict[str, Any]],
    origin: dict[str, Any] | None = None,
    orientation: str = "south",
    allowed_materials: set[str] | None = None,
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
        dx, dz = dimensions["depth"] - 1 - z, x
    else:
        dx, dz = z, dimensions["width"] - 1 - x

    world = {"x": origin["x"] + dx, "y": origin["y"] + y, "z": origin["z"] + dz}
    if bounds:
        for axis in ("x", "y", "z"):
            low, high = bounds[axis]["min"], bounds[axis]["max"]
            if not low <= world[axis] <= high:
                raise BlueprintValidationError(
                    f"transformed block {axis}={world[axis]} is outside inclusive world bounds {low}..{high}"
                )
    return world
