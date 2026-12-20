export interface BlueprintBlock {
  x: number;
  y: number;
  z: number;
  material_id: string;
  role?: string;
  confidence?: number;
}

export interface BlueprintLayer {
  y: number;
  label: string;
  block_count: number;
}

export interface BlueprintMaterialTotal {
  material_id: string;
  count: number;
}

export interface Blueprint {
  schema_version: 1;
  blueprint_id: string;
  source_plan_id: string;
  version: number;
  dimensions: { width: number; height: number; depth: number };
  origin: { x: number; y: number; z: number };
  orientation: 'north' | 'east' | 'south' | 'west';
  blocks: BlueprintBlock[];
  layers: BlueprintLayer[];
  material_totals: BlueprintMaterialTotal[];
  uncertainties: string[];
  approved_at: string | null;
}

export type BlueprintView = 'isometric' | 'layer';
