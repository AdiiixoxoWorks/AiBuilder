import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Box, CheckCircle2, Crosshair, Layers, MapPin, Package, Pencil, Plus, RefreshCw, RotateCcw, Save, Shield, Trash2, Undo2, Redo2, Wand2,
} from 'lucide-react';
import { get, patch, post, put } from '../api';
import type { Blueprint, BlueprintBlock, BlueprintSummary, TerrainObservation, TerrainSurvey } from '../blueprint';
import { materialLabel } from '../blueprint';
import BlueprintPreview, { type GuideHighlight } from './BlueprintPreview';
import { Badge, EmptyState, ErrorBanner, KV, Panel, Spinner } from '../ui';

const COMMON_MATERIALS = [
  'stone_bricks', 'cobblestone', 'stone', 'deepslate_bricks', 'oak_planks', 'spruce_planks', 'dark_oak_planks',
  'oak_log', 'spruce_log', 'dark_oak_log', 'glass', 'glass_pane', 'oak_stairs', 'spruce_stairs', 'dark_oak_stairs',
  'oak_slab', 'dark_oak_slab', 'oak_door', 'spruce_door', 'dark_oak_door', 'oak_fence', 'lantern', 'torch',
  'glowstone', 'white_concrete', 'red_concrete', 'black_concrete', 'quartz_block', 'deepslate_tiles',
];

type EditOp =
  | { kind: 'set'; blocks: Array<{ x: number; y: number; z: number; material_id: string }>; next?: Array<{ x: number; y: number; z: number; material_id: string }>; label: string }
  | { kind: 'remove'; blocks: Array<{ x: number; y: number; z: number; material_id: string; role?: string }>; label: string }
  | { kind: 'add'; blocks: Array<{ x: number; y: number; z: number }>; label: string };

function parsePalette(text: string): string[] {
  return text.split(',').map((s) => s.trim().replace(/^minecraft:/, '')).filter(Boolean).slice(0, 9);
}

function defaultSurvey(): TerrainSurvey {
  return {
    observations: [], protected_areas: [], location: null, footprint_origin: null,
    max_cut: 0, max_fill: 400, floor_offset: 1, strategy: 'stepped_fill',
  };
}

export function BlueprintPage({ detail, busy, setBusy, onRefreshAll, onToast, onError, onOpenPlan, onOpenNewBuild }: any) {
  const project = detail?.project || null;
  const pid = project?.id || null;
  const [blueprint, setBlueprint] = useState<Blueprint | null>(detail?.blueprint || null);
  const [versions, setVersions] = useState<BlueprintSummary[]>([]);
  const [survey, setSurvey] = useState<TerrainSurvey>(defaultSurvey());
  const [terrainSummary, setTerrainSummary] = useState<any>(null);
  const [selected, setSelected] = useState<BlueprintBlock | null>(null);
  const [localError, setLocalError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  // Step guide and saved material checklist progress
  const [guideEnabled, setGuideEnabled] = useState(true);
  const [guideIndex, setGuideIndex] = useState(0);
  const [checklistProgress, setChecklistProgress] = useState<Record<string, number>>({});
  const [checklistDrafts, setChecklistDrafts] = useState<Record<string, string>>({});
  const [checklistBusy, setChecklistBusy] = useState<string | null>(null);

  // Generation form
  const [mode, setMode] = useState<'exact' | 'terrain'>('exact');
  const [orientation, setOrientation] = useState<'north' | 'south' | 'east' | 'west'>('south');
  const [dims, setDims] = useState({ width: 9, depth: 9, height: 6 });
  const [style, setStyle] = useState('');
  const [paletteText, setPaletteText] = useState('');
  const [roofStyle, setRoofStyle] = useState<'' | 'stepped' | 'flat'>('');
  const [detailLevel, setDetailLevel] = useState<'' | 'simple' | 'balanced' | 'detailed'>('');
  const [useAi, setUseAi] = useState(false);
  const [useCorners, setUseCorners] = useState(false);
  const [cornerA, setCornerA] = useState({ x: '', y: '', z: '' });
  const [cornerB, setCornerB] = useState({ x: '', y: '', z: '' });
  const [heightOverride, setHeightOverride] = useState('');
  const [terrainOpts, setTerrainOpts] = useState({ footprint_x: '', footprint_z: '', max_cut: 0, max_fill: 400, floor_offset: 1, strategy: 'stepped_fill' });

  // Editor form
  const [addForm, setAddForm] = useState({ x: 0, y: 0, z: 0, material_id: 'oak_planks' });
  const [paintMaterial, setPaintMaterial] = useState('oak_planks');
  const [replaceFrom, setReplaceFrom] = useState('');
  const [replaceTo, setReplaceTo] = useState('');
  const [editDims, setEditDims] = useState({ width: 9, height: 6, depth: 9 });
  const [editOrientation, setEditOrientation] = useState<'north' | 'south' | 'east' | 'west'>('south');
  const [regenScope, setRegenScope] = useState('all');
  const [regenLayer, setRegenLayer] = useState(0);
  const [regenSection, setRegenSection] = useState('walls');
  const [regenPalette, setRegenPalette] = useState('');
  const [regenRoof, setRegenRoof] = useState('stepped');
  const [undoStack, setUndoStack] = useState<EditOp[]>([]);
  const [redoStack, setRedoStack] = useState<EditOp[]>([]);
  const [approveNote, setApproveNote] = useState('');
  const [restoring, setRestoring] = useState<string | null>(null);

  // Terrain editor
  const [capture, setCapture] = useState({ x: '', y: '', z: '', world: 'overworld', front: 'south', verified: false });
  const [surveyObs, setSurveyObs] = useState<TerrainObservation[]>([]);
  const [protectedAreas, setProtectedAreas] = useState<Array<{ x?: number; z?: number; label?: string }>>([]);
  const [gridFill, setGridFill] = useState({ x1: 0, z1: 0, x2: 6, z2: 6, base: 64, slope: 0, status: 'confirmed', surface: 'grass' });
  const [newObs, setNewObs] = useState({ x: 0, z: 0, elevation: 64, surface: 'grass', status: 'confirmed' });
  const [newProtected, setNewProtected] = useState({ x: 0, z: 0, label: 'Protected tree' });
  const [evalForm, setEvalForm] = useState({ width: 5, depth: 5, orientation: 'south', center_x: '', center_z: '', max_slope: 4 });
  const [evalResult, setEvalResult] = useState<any>(null);
  const loadedRef = useRef<string | null>(null);

  const loadAll = useCallback(async (projectId: string) => {
    setLoading(true);
    try {
      const [bpRes, verRes, terrainRes, progressRes] = await Promise.all([
        get(`/projects/${projectId}/blueprint`).catch(() => null),
        get(`/projects/${projectId}/blueprints`).catch(() => ({ blueprints: [] })),
        get(`/projects/${projectId}/terrain`).catch(() => null),
        get(`/projects/${projectId}/checklist-progress`).catch(() => null),
      ]);
      const bp: Blueprint | null = bpRes?.blueprint || null;
      setBlueprint(bp);
      setChecklistProgress(progressRes?.progress || {});
      setChecklistDrafts({});
      setVersions(verRes?.blueprints || []);
      if (bp) {
        setMode(bp.construction_mode === 'terrain' ? 'terrain' : 'exact');
        setOrientation(bp.orientation || 'south');
        setEditOrientation(bp.orientation || 'south');
        setDims({ width: bp.dimensions.width, depth: bp.dimensions.depth, height: bp.dimensions.height });
        setEditDims({ width: bp.dimensions.width, depth: bp.dimensions.depth, height: bp.dimensions.height });
        setReplaceFrom(bp.material_totals[0]?.material_id || '');
        setPaintMaterial(bp.material_totals[0]?.material_id || 'oak_planks');
        setAddForm((f) => ({ ...f, material_id: bp.material_totals[0]?.material_id || 'oak_planks' }));
        setSelected(null);
      }
      if (terrainRes?.terrain) {
        const s: TerrainSurvey = { ...defaultSurvey(), ...terrainRes.terrain };
        setSurvey(s);
        setSurveyObs(s.observations || []);
        setProtectedAreas(s.protected_areas || []);
        setTerrainSummary(terrainRes.summary || null);
        setTerrainOpts((o) => ({
          ...o,
          footprint_x: s.footprint_origin ? String(s.footprint_origin.x) : '',
          footprint_z: s.footprint_origin ? String(s.footprint_origin.z) : '',
          max_cut: s.max_cut ?? 0,
          max_fill: s.max_fill ?? 400,
          floor_offset: s.floor_offset ?? 1,
          strategy: s.strategy || 'stepped_fill',
        }));
        const loc = s.location;
        if (loc && typeof loc.x === 'number') {
          setCapture({ x: String(loc.x), y: String(loc.y ?? ''), z: String(loc.z ?? ''), world: loc.world || 'overworld', front: loc.front || 'south', verified: !!loc.verified });
        }
      } else {
        setSurvey(defaultSurvey());
        setSurveyObs([]);
        setProtectedAreas([]);
        setTerrainSummary(null);
      }
    } catch (err: any) {
      setLocalError(err?.message || 'Could not load blueprint and terrain data.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!pid) return;
    if (loadedRef.current !== pid) {
      loadedRef.current = pid;
      setLocalError('');
      setNotice('');
      setEvalResult(null);
      setUndoStack([]);
      setRedoStack([]);
      setSelected(null);
      if (detail?.blueprint) setBlueprint(detail.blueprint);
      void loadAll(pid);
    }
  }, [pid, detail?.blueprint, loadAll]);

  const refresh = async (message?: string) => {
    if (!pid) return;
    await onRefreshAll?.(pid);
    await loadAll(pid);
    if (message) { setNotice(message); onToast?.(message, 'success'); }
  };

  const run = async (key: string, fn: () => Promise<any>, success?: string) => {
    if (!pid) return;
    setBusy?.(key);
    setLocalError('');
    try {
      const res = await fn();
      await refresh(success);
      return res;
    } catch (err: any) {
      const msg = err?.message || 'Request failed.';
      setLocalError(msg);
      onError?.(msg);
      return null;
    } finally {
      setBusy?.(null);
    }
  };

  // Placement steps with parsed world coordinates. Each step maps to blueprint voxel keys.
  const guideSteps = useMemo(() => {
    const steps = (detail?.plan?.steps || []) as any[];
    return steps
      .filter((s) => s?.action?.action_type === 'place_at_crosshair')
      .map((step, ordinal) => {
        const keys: string[] = [];
        const hint = String(step.target_hint || step.action?.parameters?.target_hint || '');
        const re = /X\s*[:=]\s*(-?\d+),\s*Y\s*[:=]\s*(-?\d+),\s*Z\s*[:=]\s*(-?\d+)/g;
        let match: RegExpExecArray | null;
        while ((match = re.exec(hint))) keys.push(`${match[1]},${match[2]},${match[3]}`);
        return { step, ordinal, keys };
      })
      .filter((s) => s.keys.length > 0);
  }, [detail?.plan]);
  const blockByWorld = useMemo(() => {
    const map = new Map<string, BlueprintBlock>();
    for (const b of blueprint?.blocks || []) {
      const w = b.world || { x: blueprint!.origin.x + b.x, y: blueprint!.origin.y + b.y, z: blueprint!.origin.z + b.z };
      map.set(`${Math.round(w.x)},${Math.round(w.y)},${Math.round(w.z)}`, b);
    }
    return map;
  }, [blueprint]);
  const guideKey = `${pid || ''}:${blueprint?.blueprint_id || ''}:${detail?.plan?.id || ''}:${guideSteps.length}`;
  useEffect(() => {
    setGuideIndex(0);
    setChecklistDrafts({});
  }, [guideKey]);
  const safeGuideIndex = Math.min(guideIndex, Math.max(0, guideSteps.length - 1));
  const currentGuideStep = guideSteps[safeGuideIndex] || null;
  const currentGuideBlocks = currentGuideStep
    ? currentGuideStep.keys.map((k) => blockByWorld.get(k)).filter((b): b is BlueprintBlock => !!b)
    : [];
  const guideHighlight: GuideHighlight | null = guideEnabled && currentGuideStep ? {
    newKeys: new Set(currentGuideStep.keys),
    doneKeys: new Set(guideSteps.slice(0, safeGuideIndex).flatMap((s) => s.keys)),
    layer: currentGuideBlocks[0]?.y ?? 0,
    label: `Step ${safeGuideIndex + 1}/${guideSteps.length}`,
  } : null;

  if (!project) {
    return <EmptyState icon={<Box size={32} />} title="No active project" text="Create or select a project first. Then generate and edit its voxel blueprint here." action={<button className="btn btn-primary" onClick={onOpenNewBuild}><Plus size={15} /> New Build</button>} />;
  }

  const hasBlueprint = !!blueprint;
  const activeJob = detail?.active_job || null;
  const materials = blueprint?.material_checklist?.length
    ? blueprint.material_checklist
    : (blueprint?.material_totals || []).map((m) => ({ ...m, required: m.count, stack_size: 64, stacks: Math.floor(m.count / 64), remainder: m.count % 64, material_id: m.material_id }));
  const planMaterials = detail?.plan?.materials || [];
  const paletteChoices = useMemo(() => Array.from(new Set([...(blueprint?.material_totals || []).map((m) => m.material_id), ...COMMON_MATERIALS])), [blueprint]);
  const totalRequired = materials.reduce((n: number, m: any) => n + (Number(m.required) || 0), 0);
  const totalGathered = materials.reduce((n: number, m: any) => n + Math.min(Number(m.required) || 0, Math.max(0, Number(checklistProgress[m.material_id]) || 0)), 0);
  const progressPercent = totalRequired ? Math.round((100 * totalGathered) / totalRequired) : 0;

  const commitChecklist = async (materialId: string, rawValue: number) => {
    const id = String(materialId).replace('minecraft:', '');
    const item = materials.find((m: any) => m.material_id === id);
    const required = Number(item?.required) || 0;
    const value = Math.max(0, Math.min(required, Math.floor(Number(rawValue) || 0)));
    const prevValue = Number(checklistProgress[id]) || 0;
    if (value === prevValue) {
      setChecklistDrafts((d) => { const next = { ...d }; delete next[id]; return next; });
      return;
    }
    setChecklistProgress((p) => {
      const next = { ...p };
      if (value > 0) next[id] = value; else delete next[id];
      return next;
    });
    setChecklistDrafts((d) => { const next = { ...d }; delete next[id]; return next; });
    setChecklistBusy(id);
    try {
      const res = await patch(`/projects/${pid}/checklist-progress`, { material_id: id, gathered: value });
      if (res?.progress) setChecklistProgress(res.progress);
    } catch (err: any) {
      setChecklistProgress((p) => {
        const next = { ...p };
        if (prevValue > 0) next[id] = prevValue; else delete next[id];
        return next;
      });
      setChecklistDrafts((d) => ({ ...d, [id]: String(prevValue) }));
      const msg = err?.message || 'Could not save checklist progress.';
      setLocalError(msg);
      onError?.(msg);
    } finally {
      setChecklistBusy((current) => (current === id ? null : current));
    }
  };

  const resetChecklist = async () => {
    if (!pid) return;
    if (!window.confirm('Reset all gathering progress for this project? The blueprint counts stay the same.')) return;
    setChecklistBusy('__reset__');
    try {
      const res = await post(`/projects/${pid}/checklist-progress/reset`, {});
      setChecklistProgress(res?.progress || {});
      setChecklistDrafts({});
      setNotice('Material checklist progress reset.');
      onToast?.('Material checklist progress reset.', 'success');
    } catch (err: any) {
      const msg = err?.message || 'Could not reset checklist progress.';
      setLocalError(msg);
      onError?.(msg);
    } finally {
      setChecklistBusy(null);
    }
  };

  const generate = () => run('blueprint-generate', async () => {
    const body: any = {
      construction_mode: mode,
      orientation,
      width: Math.floor(Number(dims.width) || 9),
      depth: Math.floor(Number(dims.depth) || 9),
      height: Math.floor(Number(dims.height) || 6),
      use_ai: useAi,
    };
    if (style.trim()) body.style = style.trim();
    if (paletteText.trim()) body.palette = parsePalette(paletteText);
    if (roofStyle) body.roof_style = roofStyle;
    if (detailLevel) body.detail = detailLevel;
    if (heightOverride.trim() !== '') body.height_override = Math.floor(Number(heightOverride));
    if (mode === 'exact' && useCorners) {
      const nums = [cornerA.x, cornerA.y, cornerA.z, cornerB.x, cornerB.y, cornerB.z].map((v) => Number(v));
      if (nums.some((n) => !Number.isInteger(n))) throw new Error('Enter whole-number X, Y and Z values for both corners.');
      body.corner_a = { x: nums[0], y: nums[1], z: nums[2] };
      body.corner_b = { x: nums[3], y: nums[4], z: nums[5] };
    }
    if (mode === 'terrain') {
      const opts: any = {
        max_cut: Math.max(0, Math.floor(Number(terrainOpts.max_cut) || 0)),
        max_fill: Math.max(0, Math.floor(Number(terrainOpts.max_fill) || 0)),
        floor_offset: Math.floor(Number(terrainOpts.floor_offset) || 0),
        strategy: terrainOpts.strategy,
      };
      if (terrainOpts.footprint_x.trim() !== '' && terrainOpts.footprint_z.trim() !== '') {
        opts.footprint_origin = { x: Math.floor(Number(terrainOpts.footprint_x)), z: Math.floor(Number(terrainOpts.footprint_z)) };
      }
      body.terrain = opts;
    }
    return post(`/projects/${pid}/blueprint/generate`, body, { timeoutMs: 0 });
  }, 'Blueprint generated. Materials and steps were recalculated. Review it, then approve.');

  const sendEdit = async (body: any, op?: EditOp) => {
    const res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, body), 'Blueprint saved as a new version. Approval was reset and totals were recalculated.');
    if (res && op) {
      setUndoStack((s) => [...s.slice(-24), op]);
      setRedoStack([]);
    }
    return res;
  };

  const undo = async () => {
    const op = undoStack[undoStack.length - 1];
    if (!op) return;
    if (op.kind === 'set') {
      const res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { set_blocks: op.blocks, note: 'Undo paint' }), 'Undid the last edit.');
      if (res) { setUndoStack((s) => s.slice(0, -1)); setRedoStack((s) => [...s, op]); }
      return;
    }
    if (op.kind === 'remove') {
      const res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { add_blocks: op.blocks.map((b) => ({ x: b.x, y: b.y, z: b.z, material_id: b.material_id, role: b.role })), note: 'Undo remove' }), 'Undid the last edit.');
      if (res) { setUndoStack((s) => s.slice(0, -1)); setRedoStack((s) => [...s, op]); }
      return;
    }
    const res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { remove_blocks: op.blocks, note: 'Undo add' }), 'Undid the last edit.');
    if (res) { setUndoStack((s) => s.slice(0, -1)); setRedoStack((s) => [...s, op]); }
  };

  const redo = async () => {
    const op = redoStack[redoStack.length - 1];
    if (!op) return;
    let res: any = null;
    if (op.kind === 'remove') {
      res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { remove_blocks: op.blocks, note: 'Redo remove' }), 'Redid the edit.');
    } else if (op.kind === 'add') {
      res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { add_blocks: op.blocks, note: 'Redo add' }), 'Redid the edit.');
    } else if (op.kind === 'set' && op.next) {
      res = await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { set_blocks: op.next, note: 'Redo paint' }), 'Redid the edit.');
    } else {
      setLocalError('Redo is not available for this edit. Paint the block again to reapply a material change.');
      return;
    }
    if (res) { setRedoStack((s) => s.slice(0, -1)); setUndoStack((s) => [...s, op]); }
  };

  const paintSelected = async () => {
    if (!selected) return;
    const material = paintMaterial.trim().replace(/^minecraft:/, '');
    if (!material) { setLocalError('Choose a material to paint the selected block.'); return; }
    const op: EditOp = { kind: 'set', blocks: [{ x: selected.x, y: selected.y, z: selected.z, material_id: selected.material_id }], next: [{ x: selected.x, y: selected.y, z: selected.z, material_id: material }], label: `Paint ${material}` };
    const res = await sendEdit({ set_blocks: [{ x: selected.x, y: selected.y, z: selected.z, material_id: material }], note: 'Paint selected block' }, op);
    if (res) { setPaintMaterial(material); }
  };

  const removeSelected = async () => {
    if (!selected) return;
    const op: EditOp = { kind: 'remove', blocks: [{ x: selected.x, y: selected.y, z: selected.z, material_id: selected.material_id, role: selected.role }], label: 'Remove block' };
    await sendEdit({ remove_blocks: [{ x: selected.x, y: selected.y, z: selected.z }], note: 'Remove selected block' }, op);
  };

  const addBlock = async () => {
    const material = addForm.material_id.trim().replace(/^minecraft:/, '');
    if (!material) { setLocalError('Enter a material id for the new block.'); return; }
    const coords = { x: Math.floor(Number(addForm.x)), y: Math.floor(Number(addForm.y)), z: Math.floor(Number(addForm.z)) };
    if ([coords.x, coords.y, coords.z].some((n) => !Number.isInteger(n))) { setLocalError('Block coordinates must be whole numbers.'); return; }
    const res = await sendEdit({ add_blocks: [{ ...coords, material_id: material, role: 'wall' }], note: 'Add block' }, { kind: 'add', blocks: [coords], label: 'Add block' });
    if (res) {
      const added = res.blueprint?.blocks?.find((b: BlueprintBlock) => b.x === coords.x && b.y === coords.y && b.z === coords.z);
      if (added) setSelected(added);
    }
  };

  const replaceMaterial = async () => {
    const from = replaceFrom.trim().replace(/^minecraft:/, '');
    const to = replaceTo.trim().replace(/^minecraft:/, '');
    if (!from || !to) { setLocalError('Choose the material to replace and the replacement material.'); return; }
    await run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, { replace_material: { [from]: to }, note: `Replace ${from} with ${to}` }), 'Material replaced across the blueprint. Totals and steps were recalculated.');
  };

  const rebuildGeometry = () => run('blueprint-edit', () => patch(`/projects/${pid}/blueprint`, {
    dimensions: { width: Math.floor(Number(editDims.width)), height: Math.floor(Number(editDims.height)), depth: Math.floor(Number(editDims.depth)) },
    orientation: editOrientation,
    note: 'Rebuild geometry with new dimensions/orientation',
  }), 'Geometry rebuilt with the new dimensions and orientation.');

  const regenerate = () => {
    const body: any = { scope: regenScope, note: `Regenerate ${regenScope}` };
    if (regenScope === 'layer') body.layer = Math.floor(Number(regenLayer));
    if (regenScope === 'section') body.section = regenSection;
    if (regenScope === 'roof') body.roof_style = regenRoof;
    if (regenPalette.trim()) body.palette = parsePalette(regenPalette);
    if (regenScope === 'all') body.orientation = orientation;
    return run('blueprint-edit', () => post(`/projects/${pid}/blueprint/regenerate`, body), `Regenerated: ${regenScope}. Materials and steps were rebuilt.`);
  };

  const approve = () => run('blueprint-approve', () => post(`/projects/${pid}/blueprint/approve`, { note: approveNote.trim() || 'Blueprint and plan approved.' }), 'Blueprint and plan approved. Start the job from the build controls when ready.');

  const restoreVersion = async (versionId: string) => {
    setRestoring(versionId);
    setLocalError('');
    try {
      const snap = (await get(`/projects/${pid}/blueprints/${versionId}`)).blueprint;
      const body: any = {
        dimensions: snap.dimensions,
        orientation: snap.orientation,
        origin: snap.origin,
        blocks: (snap.blocks || []).map((b: BlueprintBlock) => ({ x: b.x, y: b.y, z: b.z, material_id: b.material_id, role: b.role, confidence: b.confidence })),
        palette: (snap.generation?.palette || []).map((p: any) => (typeof p === 'string' ? p : p.material_id)),
        variant: snap.variant || snap.generation?.variant || 'house',
      };
      if (snap.bounds_locked && snap.bounds) {
        body.corner_a = { x: snap.bounds.x.min, y: snap.bounds.y.min, z: snap.bounds.z.min };
        body.corner_b = { x: snap.bounds.x.max, y: snap.bounds.y.max, z: snap.bounds.z.max };
      }
      await run('blueprint-restore', () => put(`/projects/${pid}/blueprint`, body), `Restored v${snap.version} geometry as a new blueprint version. Review and approve it again.`);
    } catch (err: any) {
      setLocalError(err?.message || 'Could not restore blueprint version.');
    } finally {
      setRestoring(null);
    }
  };

  // ------- terrain actions
  const saveSurvey = async (overrides: Partial<TerrainSurvey> = {}) => {
    // Send only fields accepted by TerrainUpdateRequest (strict schema, extra keys are rejected).
    const body: any = {
      observations: overrides.observations ?? surveyObs,
      protected_areas: overrides.protected_areas ?? protectedAreas,
      max_cut: Number(survey.max_cut ?? 0),
      max_fill: survey.max_fill === null || survey.max_fill === undefined || (survey.max_fill as any) === '' ? null : Number(survey.max_fill),
      floor_offset: Number(survey.floor_offset ?? 1),
      strategy: survey.strategy || 'stepped_fill',
    };
    if (survey.footprint_origin) body.footprint_origin = { x: survey.footprint_origin.x, z: survey.footprint_origin.z };
    const loc = survey.location;
    if (loc && typeof loc.x === 'number' && typeof loc.y === 'number' && typeof loc.z === 'number') {
      body.location = {
        x: loc.x, y: loc.y, z: loc.z,
        world: loc.world || '',
        front: loc.front || 'south',
        verified: !!loc.verified,
        source: loc.source === 'user-confirmed' || loc.source === 'unknown' ? loc.source : 'manual',
        note: loc.note || '',
      };
    }
    const res = await run('terrain-save', () => put(`/projects/${pid}/terrain`, body), 'Terrain survey saved.');
    if (res) {
      setSurvey({ ...defaultSurvey(), ...res.terrain });
      setSurveyObs(res.terrain?.observations || []);
      setProtectedAreas(res.terrain?.protected_areas || []);
      setTerrainSummary(res.summary || null);
    }
  };

  const captureLocation = async () => {
    const hasPos = capture.x.trim() !== '' && capture.y.trim() !== '' && capture.z.trim() !== '';
    const body: any = hasPos ? {
      position: { x: Math.floor(Number(capture.x)), y: Math.floor(Number(capture.y)), z: Math.floor(Number(capture.z)) },
      world: capture.world, front: capture.front, verified: capture.verified,
    } : {};
    const res = await run('terrain-capture', () => post(`/projects/${pid}/terrain/capture-location`, body));
    if (res) {
      setNotice(res.message || '');
      if (res.captured) onToast?.('Build location stored. Confirm the coordinates match Minecraft before generating.', res.location?.verified ? 'success' : 'warn');
      else onToast?.(res.message, 'warn');
      await refresh();
    }
  };

  const fillGrid = () => {
    const { x1, z1, x2, z2, base, slope, status, surface } = gridFill;
    const xmin = Math.min(Math.floor(x1), Math.floor(x2));
    const xmax = Math.max(Math.floor(x1), Math.floor(x2));
    const zmin = Math.min(Math.floor(z1), Math.floor(z2));
    const zmax = Math.max(Math.floor(z1), Math.floor(z2));
    const count = (xmax - xmin + 1) * (zmax - zmin + 1);
    if (count > 900) { setLocalError('Grid is too large to add at once (limit 900 cells).'); return; }
    const existing = new Map(surveyObs.map((o) => [`${o.x},${o.z}`, o]));
    for (let x = xmin; x <= xmax; x += 1) {
      for (let z = zmin; z <= zmax; z += 1) {
        existing.set(`${x},${z}`, {
          x, z,
          elevation: status === 'unknown' ? null : Math.floor(base + (z - zmin) * slope),
          surface, status: status as TerrainObservation['status'],
          confidence: status === 'confirmed' ? 1 : status === 'estimated' ? 0.5 : 0,
          source: 'guided-survey', needs_inspection: status !== 'confirmed',
        });
      }
    }
    setSurveyObs(Array.from(existing.values()).sort((a, b) => a.z - b.z || a.x - b.x));
    setNotice(`Added ${count} cell(s) to the survey draft. Press Save survey to store them.`);
  };

  const evaluateFootprints = async () => {
    const body: any = {
      width: Math.floor(Number(evalForm.width) || 5),
      depth: Math.floor(Number(evalForm.depth) || 5),
      orientation: evalForm.orientation,
      max_slope: Math.floor(Number(evalForm.max_slope) || 4),
    };
    if (evalForm.center_x.trim() !== '' && evalForm.center_z.trim() !== '') {
      body.center = { x: Math.floor(Number(evalForm.center_x)), z: Math.floor(Number(evalForm.center_z)) };
    }
    const res = await run('terrain-evaluate', () => post(`/projects/${pid}/terrain/evaluate`, body));
    if (res) setEvalResult(res);
  };

  const useCandidate = (c: any) => {
    setMode('terrain');
    setTerrainOpts((o) => ({ ...o, footprint_x: String(c.origin.x), footprint_z: String(c.origin.z) }));
    setDims((d) => ({ ...d, width: c.local_dimensions?.width ?? d.width, depth: c.local_dimensions?.depth ?? d.depth }));
    setOrientation(c.orientation || orientation);
    onToast?.(`Using footprint origin X=${c.origin.x}, Z=${c.origin.z}. Generate the terrain-adaptive blueprint when ready.`, 'info');
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-ink-700/80 bg-gradient-to-br from-ink-850 via-ink-850 to-mcb-900/20 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="kicker mb-1">Voxel design · {project.name}</div>
            <h2 className="font-display text-lg font-bold tracking-tight text-white">Blueprint & Terrain</h2>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-ink-300">
              Generate an exact or terrain-adaptive voxel blueprint, edit blocks, check exact material stacks, then approve. Approval requires the current blueprint version; editing or regenerating resets it.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {blueprint && <Badge tone={blueprint.status === 'approved' ? 'green' : 'amber'}>v{blueprint.version} · {blueprint.status || 'validated'}</Badge>}
            <Badge tone={mode === 'terrain' ? 'cyan' : 'muted'}>{mode === 'terrain' ? 'terrain-adaptive' : 'exact-coordinate'}</Badge>
            {activeJob && <Badge tone="red">Job active — editing locked</Badge>}
            <button className="btn btn-sm" onClick={() => onOpenPlan?.()} disabled={!detail?.plan}><Layers size={13} /> Construction plan</button>
            <button className="btn btn-sm btn-ghost" onClick={() => loadAll(pid)} disabled={loading}>{loading ? <Spinner /> : <RefreshCw size={13} />} Reload</button>
          </div>
        </div>
      </div>

      {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
      {notice && <div className="flex items-start gap-2 rounded-lg border border-signal/30 bg-signal/5 px-3 py-2 text-xs text-teal-100" role="status"><CheckCircle2 size={14} className="mt-0.5 shrink-0" /><span className="min-w-0 flex-1">{notice}</span><button className="opacity-70 hover:opacity-100" onClick={() => setNotice('')} aria-label="Dismiss notice">×</button></div>}

      {/* ------------------------------------------------ generate */}
      <Panel kicker="Step 1" title="Generate blueprint" icon={<Wand2 size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <button type="button" onClick={() => setMode('exact')} className={`rounded-xl border p-3 text-left transition ${mode === 'exact' ? 'border-mcb-500/70 bg-mcb-500/10' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
            <div className="flex items-center justify-between text-sm font-semibold text-white">Exact-Coordinate Mode {mode === 'exact' && <CheckCircle2 size={15} className="text-mcb-400" />}</div>
            <div className="mt-1 text-[11px] leading-relaxed text-ink-300">Build inside known bounds. Enter dimensions or two opposite world corners and a front direction. All blocks stay inside the inclusive bounds.</div>
          </button>
          <button type="button" onClick={() => setMode('terrain')} className={`rounded-xl border p-3 text-left transition ${mode === 'terrain' ? 'border-mcb-500/70 bg-mcb-500/10' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
            <div className="flex items-center justify-between text-sm font-semibold text-white">Terrain-Adaptive Mode {mode === 'terrain' && <CheckCircle2 size={15} className="text-mcb-400" />}</div>
            <div className="mt-1 text-[11px] leading-relaxed text-ink-300">Capture a location, survey the ground, evaluate footprints, then adapt a stepped foundation to the observed slope. Protected cells are never used.</div>
          </button>
        </div>
        <div className="grid gap-3 sm:grid-cols-4">
          <div><label htmlFor="bp-w" className="label mb-1 block">Width (3–41)</label><input id="bp-w" type="number" min={3} max={41} className="input" value={dims.width} onChange={(e) => setDims({ ...dims, width: Number(e.target.value) })} /></div>
          <div><label htmlFor="bp-d" className="label mb-1 block">Depth (3–41)</label><input id="bp-d" type="number" min={3} max={41} className="input" value={dims.depth} onChange={(e) => setDims({ ...dims, depth: Number(e.target.value) })} /></div>
          <div><label htmlFor="bp-h" className="label mb-1 block">Height (3–40)</label><input id="bp-h" type="number" min={3} max={40} className="input" value={dims.height} onChange={(e) => setDims({ ...dims, height: Number(e.target.value) })} /></div>
          <div>
            <label htmlFor="bp-orient" className="label mb-1 block">Front / entrance faces</label>
            <select id="bp-orient" className="select" value={orientation} onChange={(e) => setOrientation(e.target.value as any)}>
              <option value="north">North (−Z)</option><option value="south">South (+Z)</option><option value="east">East (+X)</option><option value="west">West (−X)</option>
            </select>
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-4">
          <div><label htmlFor="bp-style" className="label mb-1 block">Style</label><input id="bp-style" className="input" placeholder="house, japanese, castle…" value={style} onChange={(e) => setStyle(e.target.value)} /></div>
          <div><label htmlFor="bp-palette" className="label mb-1 block">Palette (comma separated, max 9)</label><input id="bp-palette" className="input" placeholder="stone_bricks, oak_planks, glass" value={paletteText} onChange={(e) => setPaletteText(e.target.value)} /></div>
          <div>
            <label htmlFor="bp-roof" className="label mb-1 block">Roof style</label>
            <select id="bp-roof" className="select" value={roofStyle} onChange={(e) => setRoofStyle(e.target.value as any)}><option value="">Auto</option><option value="stepped">Stepped</option><option value="flat">Flat</option></select>
          </div>
          <div>
            <label htmlFor="bp-detail" className="label mb-1 block">Detail level</label>
            <select id="bp-detail" className="select" value={detailLevel} onChange={(e) => setDetailLevel(e.target.value as any)}><option value="">Project default</option><option value="simple">Simple</option><option value="balanced">Balanced</option><option value="detailed">Detailed</option></select>
          </div>
        </div>
        <label className="flex items-start gap-2 rounded-lg border border-ink-700 bg-ink-900/50 p-3 text-xs">
          <input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} className="mt-0.5" />
          <span><strong className="block text-white">Ask the active AI provider for a design proposal</strong><span className="text-ink-400">Text prompt and optional reference images are sent only when the provider supports them and external image sharing is enabled. The AI returns a proposal; every voxel is validated by code before it can be used. Without this checkbox the generator is deterministic and offline.</span></span>
        </label>
        {mode === 'exact' && (
          <div className="rounded-lg border border-ink-700 p-3">
            <label className="flex items-center gap-2 text-xs font-medium text-white"><input type="checkbox" checked={useCorners} onChange={(e) => setUseCorners(e.target.checked)} /> Use two opposite world corners as inclusive exact bounds</label>
            {useCorners && (
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div>
                  <div className="mb-1.5 text-xs font-semibold text-white">First corner A</div>
                  <div className="grid grid-cols-3 gap-2">{([['x', cornerA.x, (v: string) => setCornerA({ ...cornerA, x: v })], ['y', cornerA.y, (v: string) => setCornerA({ ...cornerA, y: v })], ['z', cornerA.z, (v: string) => setCornerA({ ...cornerA, z: v })]] as any[]).map(([axis, val, setter]) => <div key={axis}><label className="label mb-1 block" htmlFor={`bp-a-${axis}`}>{axis.toUpperCase()}</label><input id={`bp-a-${axis}`} type="number" className="input px-2" value={val} onChange={(e) => setter(e.target.value)} /></div>)}</div>
                </div>
                <div>
                  <div className="mb-1.5 text-xs font-semibold text-white">Opposite corner B</div>
                  <div className="grid grid-cols-3 gap-2">{([['x', cornerB.x, (v: string) => setCornerB({ ...cornerB, x: v })], ['y', cornerB.y, (v: string) => setCornerB({ ...cornerB, y: v })], ['z', cornerB.z, (v: string) => setCornerB({ ...cornerB, z: v })]] as any[]).map(([axis, val, setter]) => <div key={axis}><label className="label mb-1 block" htmlFor={`bp-b-${axis}`}>{axis.toUpperCase()}</label><input id={`bp-b-${axis}`} type="number" className="input px-2" value={val} onChange={(e) => setter(e.target.value)} /></div>)}</div>
                </div>
              </div>
            )}
            {useCorners && <div className="mt-2 grid gap-2 sm:grid-cols-4"><div><label htmlFor="bp-hoverride" className="label mb-1 block">Optional height override</label><input id="bp-hoverride" type="number" min={3} max={40} className="input" value={heightOverride} onChange={(e) => setHeightOverride(e.target.value)} placeholder="Use Y span" /></div><div className="self-end text-[10px] leading-relaxed text-ink-500 sm:col-span-3">Width/depth are derived from the corner spans and swapped for east/west fronts. Negative coordinates are allowed. Rejected requests never save a blueprint.</div></div>}
          </div>
        )}
        {mode === 'terrain' && (
          <div className="grid gap-3 rounded-lg border border-sky-700/40 bg-sky-950/20 p-3 sm:grid-cols-5">
            <div><label htmlFor="ter-fx" className="label mb-1 block">Footprint origin X</label><input id="ter-fx" type="number" className="input" value={terrainOpts.footprint_x} onChange={(e) => setTerrainOpts({ ...terrainOpts, footprint_x: e.target.value })} placeholder="From survey" /></div>
            <div><label htmlFor="ter-fz" className="label mb-1 block">Footprint origin Z</label><input id="ter-fz" type="number" className="input" value={terrainOpts.footprint_z} onChange={(e) => setTerrainOpts({ ...terrainOpts, footprint_z: e.target.value })} placeholder="From survey" /></div>
            <div><label htmlFor="ter-offset" className="label mb-1 block">Floor offset (0–4)</label><input id="ter-offset" type="number" min={0} max={4} className="input" value={terrainOpts.floor_offset} onChange={(e) => setTerrainOpts({ ...terrainOpts, floor_offset: Number(e.target.value) })} /></div>
            <div><label htmlFor="ter-cut" className="label mb-1 block">Max cut blocks</label><input id="ter-cut" type="number" min={0} className="input" value={terrainOpts.max_cut} onChange={(e) => setTerrainOpts({ ...terrainOpts, max_cut: Number(e.target.value) })} /></div>
            <div><label htmlFor="ter-fill" className="label mb-1 block">Max fill blocks</label><input id="ter-fill" type="number" min={0} className="input" value={terrainOpts.max_fill} onChange={(e) => setTerrainOpts({ ...terrainOpts, max_fill: Number(e.target.value) })} /></div>
            <div className="sm:col-span-2"><label htmlFor="ter-strategy" className="label mb-1 block">Foundation strategy</label><select id="ter-strategy" className="select" value={terrainOpts.strategy} onChange={(e) => setTerrainOpts({ ...terrainOpts, strategy: e.target.value })}><option value="stepped_fill">Stepped fill — solid foundation down to the ground</option><option value="support_pillars">Support pillars — fewer fill blocks, open gaps</option></select></div>
            <div className="self-end text-[10px] leading-relaxed text-sky-100/80 sm:col-span-3">If origin is empty and a location was captured, the survey location is used as the footprint center. Excavation (cut) is never automatic; it is capped by Max cut and needs its own approval before removal. Unknown cells lower confidence and are flagged.</div>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <button className="btn btn-primary" onClick={generate} disabled={busy === 'blueprint-generate' || !!activeJob}>
            {busy === 'blueprint-generate' ? <Spinner /> : <Wand2 size={15} />} {hasBlueprint ? 'Generate new blueprint version' : 'Generate blueprint'}
          </button>
          <span className="text-[11px] text-ink-400">Generating never moves the camera or changes the Minecraft world. {hasBlueprint ? 'The previous version stays saved.' : ''}</span>
        </div>
      </Panel>

      {/* ------------------------------------------------ preview + editor */}
      {hasBlueprint && blueprint ? (
        <>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
            <div className="space-y-4">
              <Panel kicker="Build guide" title="Step-by-step placement guide" icon={<Layers size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4"
                right={<label className="flex items-center gap-1.5 text-[11px] text-ink-300"><input type="checkbox" checked={guideEnabled} onChange={(e) => setGuideEnabled(e.target.checked)} /> Highlight current step</label>}>
                {guideSteps.length === 0 ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-400">
                    <span>No placement steps yet. Generate the blueprint plan to get ordered placement steps.</span>
                    {onOpenPlan && <button className="btn btn-sm" onClick={onOpenPlan}>Open plan</button>}
                  </div>
                ) : (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      <button className="btn btn-sm" onClick={() => setGuideIndex((i) => Math.max(0, Math.min(i, guideSteps.length - 1) - 1))} disabled={safeGuideIndex <= 0}>Previous</button>
                      <button className="btn btn-sm btn-primary" onClick={() => setGuideIndex((i) => Math.min(guideSteps.length - 1, Math.max(i, 0) + 1))} disabled={safeGuideIndex >= guideSteps.length - 1}>Next step</button>
                      <select aria-label="Select guide step" className="select min-w-[200px] flex-1 text-xs" value={safeGuideIndex} onChange={(e) => setGuideIndex(Number(e.target.value))}>
                        {guideSteps.map((s, i) => <option key={s.step.id || i} value={i}>{i + 1}. {s.step.title}</option>)}
                      </select>
                      <Badge tone={safeGuideIndex >= guideSteps.length - 1 ? 'green' : 'cyan'}>{totalGathered}/{totalRequired} materials · step {safeGuideIndex + 1} of {guideSteps.length}</Badge>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-ink-800"><div className="h-full rounded-full bg-mcb-400 transition-all" style={{ width: `${guideSteps.length ? Math.round((safeGuideIndex / guideSteps.length) * 100) : 0}%` }} /></div>
                    {currentGuideStep && (
                      <div className="rounded-lg border border-ink-700 bg-ink-900/50 p-3">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <Badge tone="cyan">{currentGuideStep.step.phase_id || 'placement'}</Badge>
                          <span className="font-semibold text-white">{currentGuideStep.step.title}</span>
                          <span className="font-mono text-[10px] text-teal-200">{currentGuideBlocks.length} new block(s) highlighted</span>
                        </div>
                        <p className="mt-1.5 text-[11px] leading-relaxed text-ink-300">{currentGuideStep.step.description}</p>
                        <div className="mt-2 flex max-h-24 flex-wrap gap-1 overflow-y-auto">
                          {currentGuideStep.keys.map((k) => <span key={k} className="rounded border border-signal/30 bg-signal/10 px-1.5 py-0.5 font-mono text-[10px] text-teal-100">{k}</span>)}
                        </div>
                      </div>
                    )}
                    <div className="text-[10px] leading-relaxed text-ink-500">
                      Guide mode shows only blocks for the current step (outlined in teal) and blocks from earlier steps (dimmed). Future blocks stay hidden. The layer follows the current step; use the preview layer slider to inspect a lower completed layer. Turn off "Highlight current step" to show the full blueprint again.
                    </div>
                  </>
                )}
              </Panel>
              <BlueprintPreview blueprint={blueprint} selected={selected} onSelectBlock={setSelected} guide={guideHighlight} />
              <Panel kicker="Step 2" title="Block inspector & edit" icon={<Pencil size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4"
                right={
                  <div className="flex items-center gap-1">
                    <button className="btn btn-sm btn-ghost" onClick={undo} disabled={!undoStack.length || busy === 'blueprint-edit'} title={undoStack.length ? `Undo: ${undoStack[undoStack.length - 1].label}` : 'Nothing to undo'}><Undo2 size={13} /> Undo</button>
                    <button className="btn btn-sm btn-ghost" onClick={redo} disabled={!redoStack.length || busy === 'blueprint-edit'} title="Redo last undone add/remove"><Redo2 size={13} /> Redo</button>
                  </div>
                }>
                {selected ? (
                  <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto]">
                    <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-3 text-xs">
                      <div className="mb-1 flex flex-wrap items-center gap-1.5"><Badge tone="cyan">Selected voxel</Badge><span className="font-mono text-mcb-300">local X={selected.x} Y={selected.y} Z={selected.z}</span></div>
                      <div className="font-mono text-[11px] text-ink-200">world X={selected.world?.x ?? blueprint.origin.x + selected.x} Y={selected.world?.y ?? blueprint.origin.y + selected.y} Z={selected.world?.z ?? blueprint.origin.z + selected.z}</div>
                      <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-ink-300"><span>Material: <strong className="text-white">{materialLabel(selected.material_id)}</strong> ({selected.material_id})</span><span>Role: <strong className="text-white">{selected.role || 'wall'}</strong></span><span>Phase: <strong className="text-white">{selected.phase || '—'}</strong></span></div>
                    </div>
                    <div className="flex flex-wrap items-end gap-1.5">
                      <div><label htmlFor="bp-paint" className="label mb-1 block">Paint material</label><input id="bp-paint" list="bp-material-list" className="input w-44" value={paintMaterial} onChange={(e) => setPaintMaterial(e.target.value)} /></div>
                      <button className="btn btn-sm btn-primary" onClick={paintSelected} disabled={busy === 'blueprint-edit'}><Save size={12} /> Paint block</button>
                      <button className="btn btn-sm" onClick={removeSelected} disabled={busy === 'blueprint-edit'}><Trash2 size={12} /> Remove block</button>
                    </div>
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed border-ink-700 px-3 py-3 text-xs text-ink-400">Click a voxel in the 3D, top, front or side view to inspect its exact local and world coordinates. Double-click empty space to clear the selection.</div>
                )}
                <div className="grid gap-3 rounded-lg border border-ink-700 bg-ink-900/50 p-3 md:grid-cols-2">
                  <div>
                    <div className="label mb-1.5">Add block</div>
                    <div className="grid grid-cols-4 gap-1.5">
                      {(['x', 'y', 'z'] as const).map((axis) => <input key={axis} aria-label={`Add block ${axis.toUpperCase()}`} type="number" className="input px-2" placeholder={axis.toUpperCase()} value={(addForm as any)[axis]} onChange={(e) => setAddForm({ ...addForm, [axis]: Number(e.target.value) })} />)}
                      <input aria-label="Add block material" list="bp-material-list" className="input px-2" placeholder="material" value={addForm.material_id} onChange={(e) => setAddForm({ ...addForm, material_id: e.target.value })} />
                    </div>
                    <div className="mt-1 flex items-center justify-between gap-2"><span className="text-[10px] text-ink-500">Local integer coordinates inside {blueprint.dimensions.width}×{blueprint.dimensions.height}×{blueprint.dimensions.depth}.</span><button className="btn btn-sm" onClick={addBlock} disabled={busy === 'blueprint-edit'}><Plus size={12} /> Add</button></div>
                  </div>
                  <div>
                    <div className="label mb-1.5">Replace a material everywhere</div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <select aria-label="Material to replace" className="select w-36" value={replaceFrom} onChange={(e) => setReplaceFrom(e.target.value)}>{paletteChoices.map((m) => <option key={m} value={m}>{materialLabel(m)}</option>)}</select>
                      <span className="text-ink-400">→</span>
                      <input aria-label="Replacement material" list="bp-material-list" className="input w-36" value={replaceTo} onChange={(e) => setReplaceTo(e.target.value)} placeholder="new material" />
                      <button className="btn btn-sm" onClick={replaceMaterial} disabled={busy === 'blueprint-edit'}>Replace</button>
                    </div>
                    <div className="mt-1 text-[10px] text-ink-500">Updates every matching voxel, material totals and step materials. Nodes/coordinates stay the same.</div>
                  </div>
                </div>
                <datalist id="bp-material-list">{paletteChoices.map((m) => <option key={m} value={m} />)}</datalist>
              </Panel>
            </div>

            <div className="space-y-4">
              <Panel kicker="Step 3" title="Approve blueprint & plan" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
                <div className="space-y-1 text-xs text-ink-300">
                  <KV k="Blueprint">v{blueprint.version} · {blueprint.status || 'validated'} {blueprint.approved_at ? <Badge tone="green">approved</Badge> : <Badge tone="amber">not approved</Badge>}</KV>
                  <KV k="Blocks">{blueprint.blocks.length}</KV>
                  <KV k="Plan">{detail?.plan ? <Badge tone={detail.plan.status === 'approved' ? 'green' : 'amber'}>{detail.plan.status}</Badge> : 'Not generated'}</KV>
                  <KV k="Can start">{detail?.can_start?.allowed ? <Badge tone="green">ready</Badge> : <span className="text-amber-200">{(detail?.can_start?.reasons || [])[0] || 'Approve blueprint and plan first'}</span>}</KV>
                </div>
                {blueprint.status !== 'approved' ? (
                  <>
                    <label htmlFor="bp-approve-note" className="label block">Approval note (optional)</label>
                    <input id="bp-approve-note" className="input" value={approveNote} onChange={(e) => setApproveNote(e.target.value)} placeholder="I checked the voxel preview, bounds and materials." />
                    <button className="btn btn-primary w-full" onClick={approve} disabled={busy === 'blueprint-approve' || !detail?.plan || !!activeJob}>{busy === 'blueprint-approve' ? <Spinner /> : <CheckCircle2 size={15} />} Approve blueprint & plan</button>
                  </>
                ) : (
                  <div className="rounded-lg border border-signal/30 bg-signal/5 p-2.5 text-xs text-teal-100">Approved {blueprint.approved_at ? `at ${new Date(blueprint.approved_at).toLocaleString()}` : ''}. Start the job from the build controls. Each placement still needs your approval.</div>
                )}
                <div className="text-[10px] leading-relaxed text-ink-500">Approval is tied to this blueprint's id and design hash. Editing, regenerating or restoring resets both the blueprint and plan to draft. A stale blueprint cannot be approved or started.</div>
              </Panel>

              <Panel kicker="Rebuild" title="Dimensions, orientation & regeneration" icon={<RefreshCw size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
                <div className="grid grid-cols-3 gap-1.5">
                  {(['width', 'height', 'depth'] as const).map((k) => <div key={k}><label className="label mb-1 block" htmlFor={`edit-${k}`}>{k}</label><input id={`edit-${k}`} type="number" min={k === 'height' ? 3 : 3} max={k === 'height' ? 40 : 41} className="input px-2" value={editDims[k]} onChange={(e) => setEditDims({ ...editDims, [k]: Number(e.target.value) })} /></div>)}
                </div>
                <div className="flex flex-wrap items-end gap-1.5">
                  <div className="min-w-[130px] flex-1"><label htmlFor="edit-orient" className="label mb-1 block">Orientation</label><select id="edit-orient" className="select" value={editOrientation} onChange={(e) => setEditOrientation(e.target.value as any)}><option value="north">North</option><option value="south">South</option><option value="east">East</option><option value="west">West</option></select></div>
                  <button className="btn btn-sm" onClick={rebuildGeometry} disabled={busy === 'blueprint-edit'}>Rebuild geometry</button>
                </div>
                <div className="text-[10px] text-ink-500">Rebuilding regenerates every voxel from the dimensions, orientation, palette and style. Block edits in the current geometry are replaced. Terrain adaptation is not re-applied by rebuild.</div>
                <div className="border-t border-ink-700/60 pt-3">
                  <div className="label mb-1.5">Regenerate selected part</div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <select aria-label="Regeneration scope" className="select" value={regenScope} onChange={(e) => setRegenScope(e.target.value)}>
                      <option value="all">Whole structure</option><option value="palette">Material palette</option><option value="roof">Roof</option><option value="foundation">Foundation</option><option value="layer">Selected layer</option><option value="section">Selected section</option>
                    </select>
                    {regenScope === 'layer' && <input aria-label="Layer Y" type="number" min={0} max={Math.max(0, blueprint.dimensions.height - 1)} className="input" value={regenLayer} onChange={(e) => setRegenLayer(Number(e.target.value))} />}
                    {regenScope === 'section' && <select aria-label="Section" className="select" value={regenSection} onChange={(e) => setRegenSection(e.target.value)}><option value="walls">Walls</option><option value="foundation">Foundation</option><option value="roof">Roof</option><option value="structure">Structure</option><option value="details">Details</option></select>}
                    {regenScope === 'roof' && <select aria-label="Roof style" className="select" value={regenRoof} onChange={(e) => setRegenRoof(e.target.value)}><option value="stepped">Stepped</option><option value="flat">Flat</option></select>}
                  </div>
                  {(regenScope === 'palette' || regenScope === 'all') && <input aria-label="Replacement palette" className="input mt-1.5" placeholder="stone_bricks, oak_planks, glass…" value={regenPalette} onChange={(e) => setRegenPalette(e.target.value)} />}
                  <button className="btn btn-sm mt-2 w-full" onClick={regenerate} disabled={busy === 'blueprint-edit'}><RefreshCw size={12} /> Regenerate {regenScope}</button>
                  <div className="mt-1 text-[10px] text-ink-500">Regeneration writes real voxel data and rebuilds materials and steps. Approval is reset.</div>
                </div>
              </Panel>

              <Panel kicker="History" title="Saved versions" icon={<Save size={15} className="text-mcb-400" />} bodyClass="p-3">
                {versions.length === 0 ? <div className="text-xs text-ink-400">No saved versions yet.</div> : (
                  <div className="max-h-64 space-y-1.5 overflow-y-auto">
                    {versions.map((v) => (
                      <div key={v.blueprint_id} className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 text-[11px] ${v.blueprint_id === blueprint.blueprint_id ? 'border-mcb-500/50 bg-mcb-500/5' : 'border-ink-700 bg-ink-900/40'}`}>
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-1"><span className="font-mono font-semibold text-white">v{v.version}</span><Badge tone={v.status === 'approved' ? 'green' : 'muted'}>{v.status}</Badge>{v.blueprint_id === blueprint.blueprint_id && <Badge tone="cyan">current</Badge>}</div>
                          <div className="mt-0.5 truncate text-[10px] text-ink-400">{v.block_count ?? '—'} blocks · {v.construction_mode || 'exact'} · {v.created_at ? new Date(v.created_at).toLocaleString() : ''}</div>
                        </div>
                        {v.blueprint_id !== blueprint.blueprint_id && <button className="btn btn-sm btn-ghost" onClick={() => restoreVersion(v.blueprint_id)} disabled={restoring === v.blueprint_id || busy === 'blueprint-restore' || !!activeJob} title="Restore this version's geometry as a new version">{restoring === v.blueprint_id ? <Spinner /> : <RotateCcw size={12} />} Restore</button>}
                      </div>
                    ))}
                  </div>
                )}
                <div className="mt-1.5 text-[10px] text-ink-500">Restoring copies the old geometry into a new version; history is kept. Terrain metadata and bounds locks are not copied by restore.</div>
              </Panel>
            </div>
          </div>

          {/* ------------------------------------------------ materials */}
          <Panel kicker="Exact counts" title="Material checklist" icon={<Package size={15} className="text-mcb-400" />} bodyClass="p-0"
            right={
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={progressPercent >= 100 && totalRequired > 0 ? 'green' : 'cyan'}>{totalGathered} / {totalRequired} gathered · {progressPercent}%</Badge>
                <Badge tone="muted">{materials.length} types</Badge>
                <button className="btn btn-sm btn-ghost" onClick={resetChecklist} disabled={checklistBusy === '__reset__' || totalGathered === 0} title="Clear all gathered counts for this project">{checklistBusy === '__reset__' ? <Spinner /> : <RotateCcw size={12} />} Reset all</button>
              </div>
            }>
            <div className="border-b border-ink-700/70 px-3 py-2.5">
              <div className="mb-1 flex items-center justify-between text-[11px] text-ink-300"><span>Saved gathering progress for blueprint v{blueprint.version}</span><span className="font-mono">{progressPercent}% · {Math.max(0, totalRequired - totalGathered)} blocks remaining</span></div>
              <div className="h-2 overflow-hidden rounded-full bg-ink-800"><div className="h-full rounded-full bg-signal transition-all" style={{ width: `${Math.min(100, progressPercent)}%` }} /></div>
            </div>
            <div className="max-h-[420px] overflow-auto">
              <table className="w-full min-w-[980px] border-collapse">
                <thead className="sticky top-0 z-10 bg-ink-900/95"><tr>
                  <th className="px-2.5 py-2 text-left font-mono text-[10px] uppercase tracking-wider text-ink-300">Material</th>
                  <th className="px-2.5 py-2 text-left font-mono text-[10px] uppercase tracking-wider text-ink-300">Gathered</th>
                  <th className="px-2.5 py-2 text-right font-mono text-[10px] uppercase tracking-wider text-ink-300">Required</th>
                  <th className="px-2.5 py-2 text-right font-mono text-[10px] uppercase tracking-wider text-ink-300">Remaining</th>
                  <th className="px-2.5 py-2 text-right font-mono text-[10px] uppercase tracking-wider text-ink-300">Stacks</th>
                  <th className="px-2.5 py-2 text-right font-mono text-[10px] uppercase tracking-wider text-ink-300">Remainder</th>
                  <th className="px-2.5 py-2 text-left font-mono text-[10px] uppercase tracking-wider text-ink-300">Role / category</th>
                  <th className="px-2.5 py-2 text-left font-mono text-[10px] uppercase tracking-wider text-ink-300">Reserve recommendation</th>
                  <th className="px-2.5 py-2 text-left font-mono text-[10px] uppercase tracking-wider text-ink-300">Plan status</th>
                </tr></thead>
                <tbody>
                  {materials.map((m: any) => {
                    const planLine = planMaterials.find((p: any) => String(p.material_id).replace('minecraft:', '') === m.material_id);
                    const required = Number(m.required) || 0;
                    const gathered = Math.min(required, Math.max(0, Number(checklistProgress[m.material_id]) || 0));
                    const remaining = Math.max(0, required - gathered);
                    const done = required > 0 && gathered >= required;
                    const draft = checklistDrafts[m.material_id];
                    const saving = checklistBusy === m.material_id;
                    return (
                      <tr key={m.material_id} className={`border-t border-ink-700/60 ${done ? 'bg-signal/5' : ''}`}>
                        <td className="px-2.5 py-2 text-xs"><div className="font-medium text-white">{m.name || materialLabel(m.material_id)}</div><div className="font-mono text-[10px] text-ink-500">{m.material_id}</div></td>
                        <td className="px-2.5 py-2 text-xs">
                          <div className="flex items-center gap-1.5">
                            <input type="checkbox" checked={done} onChange={(e) => commitChecklist(m.material_id, e.target.checked ? required : 0)} disabled={saving || required === 0} aria-label={`Mark ${materialLabel(m.material_id)} fully gathered`} title={done ? 'All gathered — uncheck to clear' : 'Mark all as gathered'} />
                            <input type="number" min={0} max={required} value={draft !== undefined ? draft : String(gathered)} disabled={saving || required === 0}
                              aria-label={`Gathered count for ${materialLabel(m.material_id)}`}
                              className="input h-7 w-20 px-1.5 py-0.5 font-mono text-xs"
                              onChange={(e) => setChecklistDrafts((d) => ({ ...d, [m.material_id]: e.target.value }))}
                              onBlur={(e) => commitChecklist(m.material_id, e.target.value === '' ? 0 : Number(e.target.value))}
                              onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }} />
                            <span className="text-[10px] text-ink-500">/ {required}</span>
                            {saving && <Spinner />}
                          </div>
                        </td>
                        <td className="px-2.5 py-2 text-right font-mono text-xs font-bold text-white">{m.required}</td>
                        <td className={`px-2.5 py-2 text-right font-mono text-xs ${remaining === 0 ? 'text-teal-300' : 'text-amber-200'}`}>{remaining}</td>
                        <td className="px-2.5 py-2 text-right font-mono text-xs text-ink-100">{m.stacks}</td>
                        <td className="px-2.5 py-2 text-right font-mono text-xs text-ink-100">{m.remainder}</td>
                        <td className="px-2.5 py-2 text-xs text-ink-300"><Badge tone="muted">{m.role || 'material'}</Badge>{m.category && <div className="mt-0.5 text-[10px] text-ink-500">{m.category}</div>}</td>
                        <td className="px-2.5 py-2 text-xs text-ink-300">{m.reserve_recommended ? <span>+{m.reserve_recommended} optional</span> : '—'}<div className="text-[10px] text-ink-500">stack size {m.stack_size}</div></td>
                        <td className="px-2.5 py-2 text-xs">{planLine ? <><Badge tone={planLine.status === 'Ready' ? 'green' : planLine.gathered ? 'cyan' : 'amber'}>{planLine.status || (planLine.gathered ? 'gathered' : 'needed')}</Badge><div className="mt-0.5 font-mono text-[10px] text-ink-400">have {planLine.have ?? 0} · remaining {planLine.remaining ?? '—'}</div></> : <span className="text-ink-500">—</span>}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="border-t border-ink-700/70 px-3 py-2 text-[10px] leading-relaxed text-ink-500">
              Required counts are exact voxel counts from blueprint v{blueprint.version}. Gathered counts are saved per project and survive page reloads. When the blueprint changes, counts are kept up to the new requirement; progress for removed materials is dropped. Reset all clears progress for this project. Inventory is never detected automatically; this checklist is manual.
            </div>
          </Panel>
        </>
      ) : (
        <EmptyState icon={<Box size={32} />} title="No blueprint yet" text="Choose Exact-Coordinate or Terrain-Adaptive Mode above and generate the first validated voxel blueprint." />
      )}

      {/* ------------------------------------------------ terrain survey */}
      <Panel kicker="Terrain-Adaptive Mode" title="Location & terrain survey" icon={<MapPin size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
        <div className="grid gap-4 xl:grid-cols-2">
          <div className="space-y-2.5 rounded-lg border border-ink-700 bg-ink-900/40 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2"><div className="text-sm font-semibold text-white">1. Capture build location</div><Badge tone={survey.location?.status === 'confirmed' ? 'green' : survey.location ? 'amber' : 'muted'}>{survey.location ? (survey.location.status === 'confirmed' ? 'confirmed' : 'estimated / unverified') : 'not captured'}</Badge></div>
            <p className="text-[11px] leading-relaxed text-ink-300">AiBuilder cannot read exact Minecraft coordinates from a screenshot. Stand at the site, open Minecraft's coordinate display, then enter the values here. Mark them <strong>confirmed</strong> only after you compare them with the game.</p>
            <div className="grid grid-cols-3 gap-2">
              {(['x', 'y', 'z'] as const).map((axis) => <div key={axis}><label htmlFor={`cap-${axis}`} className="label mb-1 block">{axis.toUpperCase()}</label><input id={`cap-${axis}`} type="number" className="input px-2" value={(capture as any)[axis]} onChange={(e) => setCapture({ ...capture, [axis]: e.target.value })} /></div>)}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div><label htmlFor="cap-world" className="label mb-1 block">World / dimension (optional)</label><input id="cap-world" className="input" value={capture.world} onChange={(e) => setCapture({ ...capture, world: e.target.value })} /></div>
              <div><label htmlFor="cap-front" className="label mb-1 block">Front faces</label><select id="cap-front" className="select" value={capture.front} onChange={(e) => setCapture({ ...capture, front: e.target.value })}><option value="north">North</option><option value="south">South</option><option value="east">East</option><option value="west">West</option></select></div>
            </div>
            <label className="flex items-center gap-2 text-xs text-ink-200"><input type="checkbox" checked={capture.verified} onChange={(e) => setCapture({ ...capture, verified: e.target.checked })} /> I compared these coordinates with Minecraft and confirm them</label>
            <div className="flex flex-wrap gap-1.5">
              <button className="btn btn-primary btn-sm" onClick={captureLocation} disabled={busy === 'terrain-capture'}>{busy === 'terrain-capture' ? <Spinner /> : <Crosshair size={13} />} Capture Build Location</button>
              <button className="btn btn-sm" onClick={() => setCapture({ x: '', y: '', z: '', world: capture.world, front: capture.front, verified: false })}>Clear fields</button>
            </div>
            {survey.location && (
              <div className="rounded-lg bg-ink-850 px-2.5 py-2 text-[11px] text-ink-300">
                Stored location: <span className="font-mono text-white">X={survey.location.x} Y={survey.location.y} Z={survey.location.z}</span> · world {survey.location.world || 'unspecified'} · front {survey.location.front || '—'} · source {survey.location.source || 'manual'} · status <Badge tone={survey.location.status === 'confirmed' ? 'green' : 'amber'}>{survey.location.status || 'estimated'}</Badge>
              </div>
            )}
          </div>

          <div className="space-y-2.5 rounded-lg border border-ink-700 bg-ink-900/40 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-semibold text-white">2. Survey terrain observations</div>
              {terrainSummary && <div className="flex flex-wrap gap-1"><Badge tone="green">{terrainSummary.confirmed} confirmed</Badge><Badge tone="amber">{terrainSummary.estimated} estimated</Badge><Badge tone="muted">{terrainSummary.unknown} unknown</Badge><Badge tone={terrainSummary.complete ? 'green' : 'amber'}>{terrainSummary.complete ? 'complete' : 'incomplete'}</Badge></div>}
            </div>
            <p className="text-[11px] leading-relaxed text-ink-300">Walk or fly around the site, inspect the ground from several angles, and record each area with a status. Unseen cells stay <strong>unknown</strong>; they are never treated as known. The grid helper fills a rectangle with elevations increasing by a fixed step per Z cell (0 = flat).</p>
            <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-6">
              {([['x1', 'From X'], ['z1', 'From Z'], ['x2', 'To X'], ['z2', 'To Z'], ['base', 'Ground Y'], ['slope', 'Y per +Z']] as any[]).map(([k, label]) => <div key={k}><label className="label mb-0.5 block" htmlFor={`gf-${k}`}>{label}</label><input id={`gf-${k}`} type="number" className="input px-2" value={(gridFill as any)[k]} onChange={(e) => setGridFill({ ...gridFill, [k]: Number(e.target.value) })} /></div>)}
            </div>
            <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
              <div><label htmlFor="gf-status" className="label mb-0.5 block">Status</label><select id="gf-status" className="select" value={gridFill.status} onChange={(e) => setGridFill({ ...gridFill, status: e.target.value })}><option value="confirmed">Confirmed</option><option value="estimated">Estimated</option><option value="unknown">Unknown</option></select></div>
              <div><label htmlFor="gf-surface" className="label mb-0.5 block">Surface</label><select id="gf-surface" className="select" value={gridFill.surface} onChange={(e) => setGridFill({ ...gridFill, surface: e.target.value })}>{['grass', 'dirt', 'stone', 'sand', 'water', 'tree', 'building', 'cliff', 'snow', 'gravel', 'other'].map((s) => <option key={s} value={s}>{s}</option>)}</select></div>
              <button className="btn btn-sm self-end" onClick={fillGrid}><Plus size={12} /> Fill grid (draft)</button>
              <button className="btn btn-sm btn-ghost self-end" onClick={() => { setSurveyObs([]); setNotice('Survey draft cleared. Press Save survey to store an empty survey.'); }}>Clear cells</button>
            </div>
            <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-5">
              <div><label htmlFor="obs-x" className="label mb-0.5 block">X</label><input id="obs-x" type="number" className="input px-2" value={newObs.x} onChange={(e) => setNewObs({ ...newObs, x: Number(e.target.value) })} /></div>
              <div><label htmlFor="obs-z" className="label mb-0.5 block">Z</label><input id="obs-z" type="number" className="input px-2" value={newObs.z} onChange={(e) => setNewObs({ ...newObs, z: Number(e.target.value) })} /></div>
              <div><label htmlFor="obs-elev" className="label mb-0.5 block">Elevation Y</label><input id="obs-elev" type="number" className="input px-2" value={newObs.elevation} onChange={(e) => setNewObs({ ...newObs, elevation: Number(e.target.value) })} /></div>
              <div><label htmlFor="obs-status" className="label mb-0.5 block">Status</label><select id="obs-status" className="select" value={newObs.status} onChange={(e) => setNewObs({ ...newObs, status: e.target.value })}><option value="confirmed">Confirmed</option><option value="estimated">Estimated</option><option value="unknown">Unknown</option></select></div>
              <button className="btn btn-sm self-end" onClick={() => {
                const obs: TerrainObservation = { x: Math.floor(newObs.x), z: Math.floor(newObs.z), elevation: newObs.status === 'unknown' ? null : Math.floor(newObs.elevation), surface: newObs.surface, status: newObs.status as any, confidence: newObs.status === 'confirmed' ? 1 : newObs.status === 'estimated' ? 0.5 : 0, source: 'guided-survey', needs_inspection: newObs.status !== 'confirmed' };
                setSurveyObs((old) => [...old.filter((o) => !(o.x === obs.x && o.z === obs.z)), obs]);
              }}><Plus size={12} /> Add cell</button>
            </div>
            <div className="max-h-56 overflow-auto rounded-lg border border-ink-700">
              <table className="w-full border-collapse text-xs">
                <thead className="sticky top-0 bg-ink-900/95"><tr><th className="px-2 py-1.5 text-left font-mono text-[10px] text-ink-300">X</th><th className="px-2 py-1.5 text-left font-mono text-[10px] text-ink-300">Z</th><th className="px-2 py-1.5 text-left font-mono text-[10px] text-ink-300">Ground Y</th><th className="px-2 py-1.5 text-left font-mono text-[10px] text-ink-300">Status</th><th className="px-2 py-1.5 text-left font-mono text-[10px] text-ink-300">Surface</th><th /></tr></thead>
                <tbody>
                  {surveyObs.map((o, idx) => (
                    <tr key={`${o.x},${o.z}`} className="border-t border-ink-700/60">
                      <td className="px-2 py-1 font-mono">{o.x}</td><td className="px-2 py-1 font-mono">{o.z}</td>
                      <td className="px-2 py-1"><input aria-label={`Elevation at ${o.x},${o.z}`} type="number" className="input h-7 w-20 px-1.5 py-0.5 text-xs" value={o.elevation ?? ''} disabled={o.status === 'unknown'} onChange={(e) => setSurveyObs((rows) => rows.map((r, i) => i === idx ? { ...r, elevation: e.target.value === '' ? null : Number(e.target.value) } : r))} /></td>
                      <td className="px-2 py-1"><select aria-label={`Status at ${o.x},${o.z}`} className="select h-7 w-28 px-1.5 py-0.5 text-xs" value={o.status} onChange={(e) => { const status = e.target.value as TerrainObservation['status']; setSurveyObs((rows) => rows.map((r, i) => i === idx ? { ...r, status, elevation: status === 'unknown' ? null : (r.elevation ?? 64), confidence: status === 'confirmed' ? 1 : status === 'estimated' ? 0.5 : 0, needs_inspection: status !== 'confirmed' } : r)); }}><option value="confirmed">Confirmed</option><option value="estimated">Estimated</option><option value="unknown">Unknown</option></select></td>
                      <td className="px-2 py-1"><input aria-label={`Surface at ${o.x},${o.z}`} className="input h-7 w-24 px-1.5 py-0.5 text-xs" value={o.surface || ''} onChange={(e) => setSurveyObs((rows) => rows.map((r, i) => i === idx ? { ...r, surface: e.target.value } : r))} /></td>
                      <td className="px-2 py-1 text-right"><button className="btn btn-ghost btn-sm p-1 text-ink-400 hover:text-mcb-300" onClick={() => setSurveyObs((rows) => rows.filter((_, i) => i !== idx))} aria-label={`Remove observation ${o.x},${o.z}`}><Trash2 size={12} /></button></td>
                    </tr>
                  ))}
                  {surveyObs.length === 0 && <tr><td colSpan={6} className="px-3 py-4 text-center text-ink-400">No observation cells yet. Use the grid helper or add cells one by one.</td></tr>}
                </tbody>
              </table>
            </div>
            <div className="grid gap-2 sm:grid-cols-5">
              <div><label htmlFor="ter-maxcut2" className="label mb-0.5 block">Max cut</label><input id="ter-maxcut2" type="number" min={0} className="input px-2" value={survey.max_cut ?? 0} onChange={(e) => setSurvey({ ...survey, max_cut: Number(e.target.value) })} /></div>
              <div><label htmlFor="ter-maxfill2" className="label mb-0.5 block">Max fill</label><input id="ter-maxfill2" type="number" min={0} className="input px-2" value={survey.max_fill ?? 400} onChange={(e) => setSurvey({ ...survey, max_fill: e.target.value === '' ? null : Number(e.target.value) })} /></div>
              <div><label htmlFor="ter-offset2" className="label mb-0.5 block">Floor offset</label><input id="ter-offset2" type="number" min={0} max={4} className="input px-2" value={survey.floor_offset ?? 1} onChange={(e) => setSurvey({ ...survey, floor_offset: Number(e.target.value) })} /></div>
              <div className="sm:col-span-2"><label htmlFor="ter-strategy2" className="label mb-0.5 block">Foundation strategy</label><select id="ter-strategy2" className="select" value={survey.strategy || 'stepped_fill'} onChange={(e) => setSurvey({ ...survey, strategy: e.target.value })}><option value="stepped_fill">Stepped fill</option><option value="support_pillars">Support pillars</option></select></div>
            </div>
            <button className="btn btn-primary btn-sm" onClick={() => saveSurvey()} disabled={busy === 'terrain-save'}>{busy === 'terrain-save' ? <Spinner /> : <Save size={13} />} Save survey ({surveyObs.length} cells)</button>
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-2">
          <div className="space-y-2.5 rounded-lg border border-ink-700 bg-ink-900/40 p-3">
            <div className="text-sm font-semibold text-white">3. Protected areas</div>
            <p className="text-[11px] leading-relaxed text-ink-300">Mark trees, buildings or other features that must not be changed. Any footprint that touches a protected cell is rejected and never recommended.</p>
            <div className="grid grid-cols-4 gap-1.5">
              <div><label htmlFor="prot-x" className="label mb-0.5 block">X</label><input id="prot-x" type="number" className="input px-2" value={newProtected.x} onChange={(e) => setNewProtected({ ...newProtected, x: Number(e.target.value) })} /></div>
              <div><label htmlFor="prot-z" className="label mb-0.5 block">Z</label><input id="prot-z" type="number" className="input px-2" value={newProtected.z} onChange={(e) => setNewProtected({ ...newProtected, z: Number(e.target.value) })} /></div>
              <div className="col-span-1"><label htmlFor="prot-label" className="label mb-0.5 block">Label</label><input id="prot-label" className="input px-2" value={newProtected.label} onChange={(e) => setNewProtected({ ...newProtected, label: e.target.value })} /></div>
              <button className="btn btn-sm self-end" onClick={() => setProtectedAreas((old) => [...old, { x: Math.floor(newProtected.x), z: Math.floor(newProtected.z), label: newProtected.label }])}><Plus size={12} /> Add</button>
            </div>
            {protectedAreas.length === 0 ? <div className="text-[11px] text-ink-400">No protected cells. The tree preservation acceptance scenario needs at least one protected tree cell.</div> : (
              <div className="flex flex-wrap gap-1.5">
                {protectedAreas.map((p, i) => (
                  <span key={i} className="inline-flex items-center gap-1 rounded-md border border-signal/30 bg-signal/10 px-2 py-1 text-[11px] text-teal-100">{p.label || 'Protected'} ({p.x ?? '—'},{p.z ?? '—'})<button onClick={() => setProtectedAreas((old) => old.filter((_, j) => j !== i))} aria-label={`Remove protected area ${i + 1}`}><Trash2 size={11} /></button></span>
                ))}
              </div>
            )}
            <button className="btn btn-sm" onClick={() => saveSurvey({ protected_areas: protectedAreas })} disabled={busy === 'terrain-save'}>Save protected areas</button>
          </div>

          <div className="space-y-2.5 rounded-lg border border-ink-700 bg-ink-900/40 p-3">
            <div className="text-sm font-semibold text-white">4. Evaluate footprints & choose origin</div>
            <p className="text-[11px] leading-relaxed text-ink-300">Scores candidate footprints against slope, unknown cells, obstacles and protected cells. A candidate is feasible only when every cell is observed, obstacle-free, within the slope limit and away from protected cells.</p>
            <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-6">
              <div><label htmlFor="ev-w" className="label mb-0.5 block">Width</label><input id="ev-w" type="number" min={1} max={41} className="input px-2" value={evalForm.width} onChange={(e) => setEvalForm({ ...evalForm, width: Number(e.target.value) })} /></div>
              <div><label htmlFor="ev-d" className="label mb-0.5 block">Depth</label><input id="ev-d" type="number" min={1} max={41} className="input px-2" value={evalForm.depth} onChange={(e) => setEvalForm({ ...evalForm, depth: Number(e.target.value) })} /></div>
              <div><label htmlFor="ev-orient" className="label mb-0.5 block">Front</label><select id="ev-orient" className="select px-1" value={evalForm.orientation} onChange={(e) => setEvalForm({ ...evalForm, orientation: e.target.value })}><option value="north">N</option><option value="south">S</option><option value="east">E</option><option value="west">W</option></select></div>
              <div><label htmlFor="ev-cx" className="label mb-0.5 block">Center X</label><input id="ev-cx" type="number" className="input px-2" value={evalForm.center_x} onChange={(e) => setEvalForm({ ...evalForm, center_x: e.target.value })} /></div>
              <div><label htmlFor="ev-cz" className="label mb-0.5 block">Center Z</label><input id="ev-cz" type="number" className="input px-2" value={evalForm.center_z} onChange={(e) => setEvalForm({ ...evalForm, center_z: e.target.value })} /></div>
              <div><label htmlFor="ev-slope" className="label mb-0.5 block">Max slope</label><input id="ev-slope" type="number" min={0} max={40} className="input px-2" value={evalForm.max_slope} onChange={(e) => setEvalForm({ ...evalForm, max_slope: Number(e.target.value) })} /></div>
            </div>
            <button className="btn btn-primary btn-sm" onClick={evaluateFootprints} disabled={busy === 'terrain-evaluate'}>{busy === 'terrain-evaluate' ? <Spinner /> : <Crosshair size={13} />} Evaluate footprints</button>
            {evalResult && (
              <div className="space-y-1.5">
                <div className="text-xs">{evalResult.feasible ? <Badge tone="green">Feasible footprint found</Badge> : <Badge tone="red">No feasible footprint yet</Badge>} <span className="text-[11px] text-ink-400">{(evalResult.candidates || []).length} candidate(s)</span></div>
                {(evalResult.reasons || []).map((r: string, i: number) => <div key={i} className="text-[11px] text-amber-200">{r}</div>)}
                <div className="max-h-52 space-y-1 overflow-y-auto">
                  {(evalResult.candidates || []).map((c: any, i: number) => (
                    <div key={i} className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] ${c.feasible ? 'border-signal/30 bg-signal/5' : 'border-ink-700 bg-ink-900/50'}`}>
                      <div className="min-w-0 flex-1">
                        <div className="font-mono text-white">origin X={c.origin.x} Y={c.origin.y} Z={c.origin.z}</div>
                        <div className="text-ink-400">slope {c.slope} · unknown {c.unknown_cells} · estimates {c.estimated_cells} · obstacles {c.obstacles?.length || 0} · score {c.score}</div>
                        {c.reasons?.length > 0 && <div className="text-amber-200">{c.reasons.join('; ')}</div>}
                      </div>
                      <Badge tone={c.feasible ? 'green' : 'amber'}>{c.feasible ? 'fits' : 'no'}</Badge>
                      <button className="btn btn-sm btn-ghost" onClick={() => useCandidate(c)}>Use origin</button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        {blueprint?.terrain && (
          <div className="rounded-lg border border-sky-700/40 bg-sky-950/20 p-3 text-xs text-sky-100">
            <div className="mb-1 font-semibold">Adapted blueprint terrain summary</div>
            <div className="grid gap-2 sm:grid-cols-4">
              <div><div className="label text-sky-300">Ground range</div>{blueprint.terrain.min_ground}..{blueprint.terrain.max_ground} (slope {blueprint.terrain.slope})</div>
              <div><div className="label text-sky-300">Floor Y</div>{blueprint.terrain.floor_y}</div>
              <div><div className="label text-sky-300">Foundation fill</div>{blueprint.terrain.fill_blocks} blocks ({blueprint.terrain.strategy})</div>
              <div><div className="label text-sky-300">Excavation (needs approval)</div>{blueprint.terrain.excavate_blocks} blocks</div>
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <Badge tone={blueprint.observation_status === 'confirmed' ? 'green' : blueprint.observation_status === 'estimated' ? 'amber' : 'red'}>Terrain status: {blueprint.observation_status || 'unknown'}</Badge>
              <Badge tone="muted">Confidence {Math.round((blueprint.confidence ?? 0.85) * 100)}%</Badge>
              {blueprint.terrain.unknown_cells?.length > 0 && <span className="text-amber-200">{blueprint.terrain.unknown_cells.length} unknown footprint cell(s) — heights are estimated; inspect before approving.</span>}
              {blueprint.terrain.excavate_blocks > 0 && <span className="text-amber-200">Terrain removal steps are approval-gated and must be approved one by one.</span>}
            </div>
            {blueprint.protected_areas && blueprint.protected_areas.length > 0 && <div className="mt-1.5 text-[11px] text-sky-200">Protected features recorded: {blueprint.protected_areas.map((p) => `${p.label || 'Protected'} (${p.x ?? '—'},${p.z ?? '—'})`).join(', ')}</div>}
          </div>
        )}
        <div className="rounded-lg border border-ink-700 bg-ink-900/40 p-3 text-[11px] leading-relaxed text-ink-400">
          <strong className="text-ink-200">Honest limits:</strong> this is a guided terrain survey, not an automatic 3D scan. Screenshots and camera movement help you inspect the site, but the app does not derive exact coordinates or block-level elevations from images. Terrain is only as accurate as the observations you enter. If the real terrain differs at construction time, the controller pauses on mismatch; update the survey, regenerate, and approve again.
        </div>
      </Panel>
    </div>
  );
}

export default BlueprintPage;
