# Voxel Blueprint & Terrain Pipeline

This document describes the implemented blueprint workflow. It replaces the earlier aspirational design note.

## Implemented workflow

1. Create a project (New Build) and choose **Exact-Coordinate Mode** or **Terrain-Adaptive Mode** and the front direction.
2. Open **Blueprint & Terrain** in the sidebar (or the Blueprint button on a project/plan card).
3. Generate a validated voxel blueprint:
   - **Exact-Coordinate Mode**: dimensions (3–41 wide, 3–41 deep, 3–40 high) or two opposite world corners (inclusive), optional height override, front direction, style, palette, roof style, detail level, and optional AI proposal.
   - **Terrain-Adaptive Mode**: requires a saved terrain survey and a footprint origin or captured location. Builds a stepped or support-pillar foundation and records fill/excavation.
4. Inspect the blueprint in the interactive editor: 3D orbit (drag), zoom, pan (Shift+drag), grid, axes, terrain overlay, layer isolation, material visibility, top-down floor plans, and front/side elevations. Click any voxel to see local and world coordinates, role and phase.
5. Edit the real voxel data: add a block, remove the selected block, paint the selected block, replace a material everywhere, rebuild geometry with new dimensions/orientation, or regenerate all / palette / roof / foundation / a layer / a section. Undo/redo covers block add, remove and paint edits. Every change creates a new blueprint version and recalculates materials and construction steps.
6. Restore an earlier saved version from **Saved versions**. Restore copies the old geometry into a new version; history is kept.
7. Follow the **Step-by-step placement guide** above the preview. Steps come from the plan's `place_at_crosshair` actions, mapped to voxels by their exact world coordinates. The current step's new blocks are outlined in teal, blocks from earlier steps stay visible but dimmed, and future blocks stay hidden. Use Previous/Next or the step selector; the preview layer follows the current step. Turn off **Highlight current step** to show the full blueprint again.
8. Review the exact material checklist: required count from voxels, stack count, remainder, stack size (item-specific, e.g. signs 16, buckets/tools 1, most blocks 64), role/category, optional reserve recommendation, and plan inventory status. Enter gathered counts or tick a material as fully gathered; overall and per-material progress are shown and saved per project. **Reset all** clears saved progress. When the blueprint changes, saved counts are clamped to the new requirement and removed materials lose their saved progress.
9. Approve the blueprint and plan. Approval is bound to the blueprint id and design hash. Any edit, regeneration, restore, plan revision or dimension change resets approval to draft. A stale blueprint cannot be approved or used to start a job (`409 blueprint_stale`).

## Coordinate convention

- Blueprint coordinates are local voxel coordinates: `x` 0..width-1, `y` 0..height-1 (up), `z` 0..depth-1.
- Dimensions are **block counts**, not maximum offsets. Bounds are inclusive.
- The **front facade / entrance is local `z = depth - 1`**. Door and entrance face this side.
- `origin` is the world coordinate of local `(0,0,0)`.
- Orientation transform:
  - north: `(W-1-x, y, D-1-z)`
  - south: `(x, y, z)`
  - east (front → world +X): `(D span mapped to world X; world Z = origin.z + W-1-x)`
  - west (front → world −X): world Z = origin.z + x, world X = origin.x + D-1-z
  - east/west swap the world X and Z spans. See `backend/app/blueprint.py::transform_block_to_world` and tests in `backend/tests/test_blueprint_pipeline.py`.
- Exact mode uses the inclusive corner bounds (`min..max` per axis) and accepts negative coordinates. Every transformed block is checked against those bounds; any block outside is rejected (`400 blueprint_invalid`). Rejected requests save nothing.

## Blueprint data model

Stored in the `blueprints` table (migration 2), one row per version per project. Saved checklist counts live in `material_checklist_progress` (migration 3), keyed by `(project_id, material_id)` with an integer `gathered` count:

- `blueprint_id`, `project_id`, `source_plan_id`, `version`, `status` (`validated`, `approved`), `design_hash`, timestamps.
- `dimensions`, `origin`, `orientation`, `construction_mode`, `bounds`, `bounds_locked`.
- `blocks`: local `x,y,z`, `world {x,y,z}`, `material_id`, `role`, `category`, `phase`, `layer`, `confidence`.
- `layers`: per-Y block count, phase, materials.
- `material_totals` (exact counts) and `material_checklist` (stacks, remainder, stack size, role, reserve recommendation).
- `terrain`: ground range, floor Y, fill/cut counts, strategy, footprint origin, ground map (with per-cell status), unknown cells, slope.
- `terrain_changes`: fill blocks and excavation blocks (world coordinates).
- `protected_areas`, `uncertainties`, `warnings`, `validation_errors`, `validation_warnings`, `confidence`, `observation_status`, `provider_used`, `generation`.
- Plan carries `blueprint_id`, `blueprint_version`, `blueprint_hash`, `blueprint_meta`; steps and finish materials are derived only from these validated voxels.

Limits: width/depth 41, height 40, maximum 8192 blocks, maximum 3000 plan steps, maximum 9 palette entries, observations capped at 5000, protected areas at 500.

## Deterministic generator and edits

- `generate_blocks` builds a house shell: complete floor/foundation layer at `y=0`, wall framing at corners, doorway on the front, windows, wall material, lighting, and stepped or flat roof. Hidden sides and interiors of reference images are inferred, not measured.
- `edit_blueprint` supports add/remove/set block, material replacement, dimensions, orientation and palette. Unknown/out-of-bounds blocks, duplicates, unsupported blocks and limit violations raise a validation error before saving.
- `regenerate_blueprint` updates the actual voxel grid for scope `all`, `palette`, `roof`, `foundation`, `layer` or `section` (`foundation`, `structure`, `walls`, `roof`, `details`). It preserves terrain metadata when present but does not re-run terrain adaptation.
- Every change allocates the next blueprint version and rebuilds plan steps and material lines.

## AI proposal validation

- Optional AI proposal is used only when the request sets `use_ai: true`.
- Chat-completions JSON proposal is requested from the active provider. Vision/images are sent only when the provider supports vision and external image sharing is enabled.
- The proposal is untrusted input. `validate_proposal` sanitizes variant, roof/detail options, palette and confidence. Proposed blocks go through the same `validate_blueprint` validation (bounds, integer coordinates, duplicates, supported block IDs, limits). Invalid proposals return `400 blueprint_ai_invalid`; provider errors return clear codes (for example `429 provider_rate_limited`, `400 provider_not_configured`). No silent provider substitution occurs.
- The AI never bypasses voxel validation, approval, or action-level GUI approvals.

## Terrain-Adaptive Mode

### Location capture

- The **Capture Build Location** button cannot read Minecraft coordinates from a screenshot. With empty fields it returns `captured: false` and explains how to read coordinates from the game.
- The user enters X, Y, Z (and optional world/dimension) manually. The stored location is `estimated` / source `manual` unless the user ticks **I compared these coordinates with Minecraft and confirm them**, which stores `confirmed` / `user-confirmed`. Unverified values are labelled unverified in the UI.

### Guided terrain survey

- Observations are `{x, z, elevation, surface, status, confidence, source, needs_inspection, note}` with status `confirmed`, `estimated` or `unknown`. Unknown cells require no elevation; duplicated cells and invalid values are rejected (`terrain_invalid`).
- The UI provides a grid helper (inclusive rectangle, ground base Y, elevation change per +Z, status, surface), single-cell add/edit/remove, and protected area cells.
- This is a guided survey, not an automatic 3D scan. Unseen terrain stays unknown; unknown cells are flagged, lower confidence and appear in warnings. Saving observations does not change the Minecraft world.

### Footprint evaluation

- `POST /terrain/evaluate` scores candidate footprints against observed cells, slope, obstacles (`water`, `lava`, `tree`, `building`, `cliff`), unknown/missing cells, distance from the chosen center, and protected cells.
- Any footprint touching a protected cell is skipped. A candidate is feasible only when every cell is observed, obstacle-free, within the slope limit and avoids protected cells.
- If nothing fits, the response explains why. The UI lets you pick a candidate origin or survey more cells.

### Foundation adaptation

- `adapt_blueprint_to_terrain` builds a foundation down to each observed ground cell up to `floor_y = max_ground + floor_offset` (calculated over the footprint; unknown cells use the highest observed elevation as a conservative fallback and are marked estimated/unknown).
- Strategies: `stepped_fill` (solid fill below every footprint cell) and `support_pillars` (fill only at perimeter/corner pillar positions; fewer fill blocks, open gaps disclosed in warnings).
- Excavation is never automatic: if lowering the floor would cut blocks, generation fails unless `max_cut` covers the count. Approved excavation creates approval-gated `remove_at_crosshair` steps in `phase_terrain`.
- Fill is limited by `max_fill`; exceeding it fails with a clear error. Terrain blueprint dimensions grow in height to include the foundation and the plan includes `phase_terrain` before `phase_foundation`.
- Protected areas are stored with the blueprint; any overlap rejects the request.
- The preview shows terrain fill/cut overlays, foundation summary, unknown cells, confidence and protects. The plan requires explicit approval before any terrain step runs.
- If real terrain differs at construction time, the controller pauses on verification mismatch; the user updates the survey and regenerates/approves. The terrain is only as accurate as the observations entered.

## Construction and verification still use guided aim

- Steps list the exact world coordinates (`X=.., Y=.., Z=..`) from the blueprint, ordered foundation/terrain fill → walls → roof → details, chunked into at most 12 blocks per placement step with a repeat count.
- **Guided aim by default.** Every placement is a guided `place_at_crosshair` step: the user aims at the listed target, attests, and approves each repeat. An opt-in Auto-build mode uses an entered start pose to walk the footprint edge and aim. A mouse click is not proof of the correct block; before/after screenshots verify a visible change only.
- Exact-coordinate placement is therefore **coordinate-planned and displayed**, not automatically executed until real GUI acceptance testing succeeds.

## Acceptance status

Verified by automated tests (`tests/test_blueprint_pipeline.py`):

- deterministic blueprint drives plan materials/steps and foundation-first order;
- exact corners, inclusive bounds, negative coordinates, north/south/east/west transforms and fronts;
- validation rejections for bad corners, height override, duplicates, out-of-bounds, unsupported blocks, stale/mismatched approval;
- edit/regenerate/dimension/palette changes recalculate materials and steps and reset approval; version snapshot restore;
- terrain survey validation, honest capture, footprint evaluation, protected areas, unknown cells, stepped fill vs pillars, fill/cut limits, approval-gated excavation;
- mocked AI proposal acceptance, malformed/out-of-bounds rejection, provider rate-limit and missing-key errors without silent substitution;
- full simulated job completion from a blueprint plan, including exact world coordinates in placement approvals, checkpoints, restart persistence;
- saved material checklist progress: validation against the current blueprint, clamping after edits, pruning after material replacement, reset, and persistence across a backend restart;
- optional manual live NVIDIA test in `tests/test_nvidia_live_manual.py` (skipped unless `RUN_NVIDIA_LIVE=1` and `NVIDIA_API_KEY` are set).

Not verified: real NVIDIA API request, real Minecraft GUI placement accuracy for coordinates, real camera/focus behavior, and macOS permissions.
