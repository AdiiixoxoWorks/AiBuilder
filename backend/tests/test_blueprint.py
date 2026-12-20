"""Tests for deterministic voxel validation and world-coordinate transforms."""
import pytest

from app.blueprint import BlueprintValidationError, transform_block_to_world, validate_blueprint


def test_validation_derives_material_totals_and_layers():
    result = validate_blueprint(
        dimensions={"width": 3, "height": 3, "depth": 3},
        blocks=[
            {"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks", "role": "foundation"},
            {"x": 1, "y": 0, "z": 0, "material_id": "stone_bricks"},
            {"x": 0, "y": 1, "z": 0, "material_id": "glass", "confidence": 0.75},
        ],
    )
    assert result["block_count"] == 3
    assert result["material_totals"] == [
        {"material_id": "glass", "count": 1},
        {"material_id": "stone_bricks", "count": 2},
    ]
    assert result["layers"] == [
        {"y": 0, "label": "Foundation / floor", "block_count": 2},
        {"y": 1, "label": "Layer Y=1", "block_count": 1},
    ]


@pytest.mark.parametrize("dimensions", [
    {"width": 2, "height": 3, "depth": 3},
    {"width": 3, "height": 41, "depth": 3},
    {"width": 3, "height": 3, "depth": 42},
])
def test_rejects_unsupported_dimensions(dimensions):
    with pytest.raises(BlueprintValidationError):
        validate_blueprint(dimensions=dimensions, blocks=[])


def test_rejects_duplicate_coordinates():
    block = {"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks"}
    with pytest.raises(BlueprintValidationError, match="duplicate"):
        validate_blueprint(
            dimensions={"width": 3, "height": 3, "depth": 3},
            blocks=[block, block],
        )


def test_rejects_out_of_bounds_local_voxel_and_unknown_material():
    with pytest.raises(BlueprintValidationError, match="outside blueprint"):
        validate_blueprint(
            dimensions={"width": 3, "height": 3, "depth": 3},
            blocks=[{"x": 3, "y": 0, "z": 0, "material_id": "stone_bricks"}],
        )
    with pytest.raises(BlueprintValidationError, match="unsupported material"):
        validate_blueprint(
            dimensions={"width": 3, "height": 3, "depth": 3},
            blocks=[{"x": 0, "y": 0, "z": 0, "material_id": "not_a_minecraft_block"}],
        )


def test_transform_checks_inclusive_world_bounds():
    block = {"x": 0, "y": 0, "z": 0}
    bounds = {"x": {"min": 10, "max": 12}, "y": {"min": 64, "max": 66}, "z": {"min": -4, "max": -2}}
    assert transform_block_to_world(
        block,
        origin={"x": 10, "y": 64, "z": -4},
        dimensions={"width": 3, "height": 3, "depth": 3},
        orientation="south",
        bounds=bounds,
    ) == {"x": 10, "y": 64, "z": -4}
    with pytest.raises(BlueprintValidationError, match="outside inclusive world bounds"):
        transform_block_to_world(
            block,
            origin={"x": 13, "y": 64, "z": -4},
            dimensions={"width": 3, "height": 3, "depth": 3},
            orientation="south",
            bounds=bounds,
        )
