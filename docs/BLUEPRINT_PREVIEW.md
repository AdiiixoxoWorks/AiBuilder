# Image-to-Blueprint Builder

## Goal

When a user uploads a reference image, the builder must show a concrete, inspectable Minecraft blueprint before construction. A written plan and a color palette are not a blueprint. The preview must describe the actual block layout the builder intends to place.

## User workflow

1. Optionally enable **Build inside exact coordinates** and enter corner A (first / upper-left reference) and corner B (opposite / lower-right reference), each as Minecraft X, Y, Z block coordinates.
2. Choose which cardinal direction the front facade/entrance should face (North, South, East, West) while setting the coordinates.
3. Upload one or more reference images and describe the build.
4. Generate a draft blueprint constrained to the inclusive coordinate bounds. Show image interpretation separately from geometry inferred by the AI.
5. Before any construction, show the blueprint itself: a 3D overview, the full layer-by-layer plans, and front/back/left/right elevations. Let the user inspect the ground-floor layer first.
6. Show a complete material checklist before construction starts: every block/material, total quantity, and a useful reserve recommendation. Clearly label plan-based quantities as estimates; once voxel geometry exists, derive exact block totals from that same geometry. For Survival, the user must gather/craft and confirm the listed materials before construction can start. Also show materials by construction phase so the user can gather in stages if desired.
7. Let the user change footprint, height, orientation, palette substitutions, and detail level. Regenerate the affected geometry and material totals after edits.
8. Show the original reference alongside the preview, dimensions, material totals, and uncertainty warnings.
9. User reviews and approves a specific blueprint version. Any geometry, palette, coordinate, front-direction, or dimension edit invalidates approval.
10. Only the approved blueprint can be converted into the existing guided placement plan. The first actual build layer must be the complete flooring/foundation layer from the approved lowest-layer blueprint; verify it before proceeding to framing/walls. The current GUI-only safety model remains in force: no automatic world edits, commands, mods, RCON, or schematic pasting.

## Coordinate input semantics

- The user enters two opposite Minecraft world-coordinate corners: A is the first / upper-left reference corner; B is the last / opposite lower-right reference corner. Each corner contains integer X, Y, Z values.
- Bounds are inclusive: `min(A.axis, B.axis)..max(A.axis, B.axis)` for each axis. Width = `abs(B.x - A.x) + 1`, depth = `abs(B.z - A.z) + 1`, and vertical span = `abs(B.y - A.y) + 1`.
- The user explicitly selects the front direction at coordinate entry: North (-Z), South (+Z), East (+X), or West (-X). The entrance/front facade must face that direction.
- The selected coordinates are world-space limits. Blueprint blocks are stored in local coordinates and transformed to world coordinates only through a single validated transform. Every transformed block must remain inside the inclusive bounds. Do not silently shift or expand the requested area.
- The initial UI validates integer coordinates and current supported dimensions (width/depth 3–41, height 3–40). This is client-side validation only; equivalent backend validation is required before this can safely control construction.

## Blueprint data contract

Use a versioned, deterministic voxel representation. Coordinates are local to the blueprint origin; X is width, Y is vertical height, and Z is depth.

```json
{
  "schema_version": 1,
  "blueprint_id": "stable-id",
  "source_plan_id": "plan-id",
  "version": 1,
  "dimensions": { "width": 15, "height": 12, "depth": 13 },
  "origin": { "x": 0, "y": 0, "z": 0 },
  "orientation": "north",
  "blocks": [
    { "x": 0, "y": 0, "z": 0, "material_id": "stone_bricks", "role": "foundation", "confidence": 0.96 }
  ],
  "layers": [
    { "y": 0, "label": "Foundation", "block_count": 169 }
  ],
  "material_totals": [{ "material_id": "stone_bricks", "count": 169 }],
  "uncertainties": ["Rear wall layout inferred from the front reference image."],
  "approved_at": null
}
```

This is an illustrative schema, not generated output. Coordinates and counts must be validated and computed by code, not trusted from free-form model text.

## Preview requirements

- **3D view:** orbit, zoom, pan, toggle grid/axes, hide individual materials, and switch between solid and transparent views.
- **Layer view:** select a Y level and see a top-down block-by-block map with a material legend.
- **Elevations:** front, back, left, and right views; unknown or inferred sides must be visibly marked.
- **Material report:** list every material with quantity before construction. When a validated voxel blueprint exists, calculate exact counts from its blocks; before that, label the existing plan-based BOM as an estimate. Include reserve guidance and optional totals grouped by build phase.
- **Reference comparison:** original image beside the preview, with visible facts and inferred details separated.
- **Scale controls:** preserve aspect ratio and show dimensions in Minecraft blocks.
- **World coordinates:** show corner A, corner B, inclusive world bounds, and the chosen front direction; reject out-of-bounds placements before approval.
- **Edit controls:** dimensions, orientation, palette mapping, and detail level. Changes produce a new version and require re-approval.
- **Export:** JSON blueprint for debugging/reproducibility. Do not claim schematic export or direct world import unless separately implemented and reviewed.

## Generation and validation

1. Analyze image(s) with a vision-capable provider only when the user has enabled image sharing for that provider. Respect the existing external-image-sharing opt-in.
2. Produce a structured geometry proposal: building parts, bounds, surfaces, openings, roof form, and material assignments.
3. Convert the proposal into a voxel grid with deterministic geometry helpers. Do not use a language model to enumerate thousands of independent blocks without validation.
4. Validate bounds, allowed material IDs, duplicate coordinates, unsupported blocks, maximum block count, and total dimensions. Reject or repair invalid geometry before preview.
5. Recompute layers and material totals from the validated voxel list.
6. Render the exact same validated voxel data that will be used to create the guided build steps. Do not render a decorative mockup that differs from the construction plan.
7. Display confidence and uncertainty. A single perspective image cannot reveal exact dimensions, hidden rooms, or unseen sides; these must be labelled as inferred and editable.
8. Snapshot blueprint data and its hash into the approved plan version. Any change to the geometry or palette invalidates approval.

## Integration points

- `backend/app/planner.py`: image interpretation and plan creation; add a separate geometry generation stage rather than overloading prose interpretation.
- `backend/app/models.py`: typed blueprint, voxel, layer, material-total, and approval-version schemas.
- `backend/app/main.py`: authenticated endpoints to retrieve/regenerate a blueprint and layer data.
- `frontend/src/types.ts`: shared blueprint types.
- `frontend/src/components/BlueprintPreview.tsx`: interactive preview and layer viewer.
- `frontend/src/components/Modals.tsx` or the plan review surface: require blueprint review before plan approval.
- Existing material/BOM code: derive finish-material counts from the voxel blueprint and reconcile with recipe/raw-input estimates for Survival mode.
- Existing safety validator and engine: continue to approve and verify every GUI action; blueprint approval is not permission to bypass action-level approvals.

## Acceptance criteria

- An uploaded image produces a blueprint preview before the user can approve a build plan.
- Before the first Minecraft placement, the user can inspect the whole blueprint and each layer, and sees a complete material list with quantities.
- The first construction phase lays the entire approved ground-floor/foundation layer before walls or roof; its completion is checked against the layer plan.
- The 3D preview, layer maps, material totals, and generated guided steps derive from the same validated block data.
- Selecting any layer shows the exact blocks and palette legend at that height.
- All four elevations and the 3D view are available.
- Inferred/unknown geometry is visibly disclosed.
- Editing dimensions, orientation, blocks, or palette increments the blueprint version and invalidates prior approval.
- Invalid coordinates, unsupported materials, duplicate positions, and over-limit builds are rejected before construction.
- Tests cover geometry validation, deterministic material totals, layer projection, approval invalidation, and image-analysis fallback when vision is unavailable.
- The fake backend can exercise the whole review flow without touching Minecraft.
- Real GUI execution remains unverified until tested against a running Minecraft Java Edition client on macOS.
