## Builder roadmap: image-to-blueprint

The image-to-blueprint work is in progress. This branch adds the versioned voxel data contract and an initial React preview component with an isometric block view, per-layer top-down maps, material visibility toggles, counts, and uncertainty notes. See [docs/BLUEPRINT_PREVIEW.md](docs/BLUEPRINT_PREVIEW.md) for the intended workflow and acceptance criteria.

**Important:** this is not yet end-to-end. The vision-to-voxel generator, validated backend blueprint API, elevation views, and integration into plan review/approval are still outstanding. The preview must eventually consume the exact validated block data used to create construction steps; it must not present a decorative approximation as the real build plan.

## Hard safety boundary