export type Orientation = 'north' | 'east' | 'south' | 'west';

export interface BlueprintWorld {
  x: number;
  y: number;
  z: number;
}

export interface BlueprintBlock {
  x: number;
  y: number;
  z: number;
  material_id: string;
  role?: string;
  category?: string;
  phase?: string;
  layer?: number;
  confidence?: number;
  world?: BlueprintWorld;
  properties?: Record<string, any>;
}

export interface BlueprintLayer {
  y: number;
  label?: string;
  phase?: string;
  block_count: number;
  materials?: Record<string, number>;
}

export interface BlueprintMaterialTotal {
  material_id: string;
  count: number;
}

export interface BlueprintMaterialChecklistItem {
  material_id: string;
  name?: string;
  category?: string;
  role?: string;
  required: number;
  stack_size: number;
  stacks: number;
  remainder: number;
  required_material?: boolean;
  optional?: boolean;
  reserve_recommended?: number;
  reserve_optional?: boolean;
  reserve_note?: string;
}

export interface TerrainChanges {
  fill?: Array<{ x: number; y: number; z: number; material_id?: string }>;
  excavate?: Array<{ x: number; y: number; z: number }>;
  fill_blocks?: number;
  excavate_blocks?: number;
}

export interface BlueprintTerrainTag {
  min_ground?: number;
  max_ground?: number;
  floor_y?: number;
  slope?: number;
  strategy?: string;
  fill_blocks?: number;
  excavate_blocks?: number;
  unknown_cells?: Array<{ x: number; z: number }>;
  ground_map?: Array<{ x: number; z: number; elevation: number; status: string; surface?: string }>;
  footprint_origin?: { x: number; z: number };
  [key: string]: any;
}

export interface Blueprint {
  schema_version?: number;
  blueprint_id: string;
  project_id?: string;
  source_plan_id?: string | null;
  version: number;
  status?: string;
  dimensions: { width: number; height: number; depth: number };
  origin: BlueprintWorld;
  orientation: Orientation;
  construction_mode?: 'exact' | 'terrain';
  bounds?: { x: { min: number; max: number }; y: { min: number; max: number }; z: { min: number; max: number } } | null;
  bounds_locked?: boolean;
  blocks: BlueprintBlock[];
  layers: BlueprintLayer[];
  material_totals: BlueprintMaterialTotal[];
  material_checklist?: BlueprintMaterialChecklistItem[];
  block_count?: number;
  uncertainties: string[];
  warnings?: string[];
  validation_errors?: string[];
  validation_warnings?: string[];
  confidence?: number;
  observation_status?: string;
  provider_used?: string;
  terrain?: BlueprintTerrainTag | null;
  terrain_changes?: TerrainChanges | null;
  protected_areas?: Array<{ x?: number; z?: number; label?: string }>;
  generation?: Record<string, any>;
  design_hash?: string;
  approved_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface BlueprintSummary {
  blueprint_id: string;
  version: number;
  status: string;
  construction_mode?: string;
  block_count?: number;
  orientation?: string;
  design_hash?: string;
  created_at?: string | null;
  approved_at?: string | null;
}

export interface TerrainObservation {
  x: number;
  z: number;
  elevation: number | null;
  surface?: string;
  status: 'confirmed' | 'estimated' | 'unknown';
  confidence?: number;
  source?: string;
  needs_inspection?: boolean;
  note?: string;
}

export interface TerrainSurvey {
  observations: TerrainObservation[];
  protected_areas: Array<{ x?: number; z?: number; label?: string; radius?: number }>;
  location?: Record<string, any> | null;
  footprint_origin?: { x: number; z: number } | null;
  max_cut?: number;
  max_fill?: number | null;
  floor_offset?: number;
  strategy?: 'stepped_fill' | 'support_pillars' | string;
}

export type BlueprintView = '3d' | 'top' | 'front' | 'side';

export function materialLabel(id: string): string {
  return String(id || '')
    .replace(/^minecraft:/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
