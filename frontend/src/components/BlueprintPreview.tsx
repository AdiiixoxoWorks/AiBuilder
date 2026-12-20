import React, { useEffect, useMemo, useRef, useState } from 'react';
import type { Blueprint, BlueprintBlock, BlueprintView } from '../blueprint';
import { materialLabel } from '../blueprint';

export interface GuideHighlight {
  newKeys: Set<string>;
  doneKeys: Set<string>;
  layer?: number;
  label?: string;
}

type Props = {
  blueprint: Blueprint;
  className?: string;
  selected?: BlueprintBlock | null;
  onSelectBlock?: (block: BlueprintBlock | null) => void;
  guide?: GuideHighlight | null;
};

function blockWorldKey(blueprint: Blueprint, b: BlueprintBlock): string {
  const origin = blueprint.origin || { x: 0, y: 0, z: 0 };
  const w = b.world || { x: origin.x + b.x, y: origin.y + b.y, z: origin.z + b.z };
  return `${Math.round(w.x)},${Math.round(w.y)},${Math.round(w.z)}`;
}

const MATERIAL_COLORS: Record<string, string> = {
  stone_bricks: '#8a8d91',
  cobblestone: '#777b80',
  deepslate_bricks: '#4f535b',
  deepslate_tiles: '#42464f',
  oak_planks: '#b58a50',
  spruce_planks: '#795638',
  birch_planks: '#c8b27a',
  dark_oak_planks: '#4d3528',
  jungle_planks: '#9b6b47',
  oak_log: '#a17a49',
  spruce_log: '#5a4028',
  dark_oak_log: '#3b2a1c',
  glass: '#9ed9e8',
  glass_pane: '#b6e2ee',
  white_concrete: '#e4e4df',
  quartz_block: '#e8e2d5',
  stone: '#9a9d9c',
  red_concrete: '#a63836',
  black_concrete: '#292a30',
  lantern: '#f2bd58',
  glowstone: '#e6c56b',
  torch: '#f6c453',
  oak_stairs: '#b0854d',
  spruce_stairs: '#755235',
  dark_oak_stairs: '#4a3325',
  oak_slab: '#b0854d',
  dark_oak_slab: '#4a3325',
  oak_door: '#a77c46',
  dark_oak_door: '#4a3325',
  spruce_door: '#74522f',
  oak_fence: '#a77c46',
};

function colorFor(material: string): string {
  if (MATERIAL_COLORS[material]) return MATERIAL_COLORS[material];
  let hash = 0;
  for (let i = 0; i < material.length; i += 1) hash = (hash * 31 + material.charCodeAt(i)) | 0;
  const hue = Math.abs(hash) % 360;
  return `hsl(${hue} 28% 58%)`;
}

function shade(color: string, amount: number): string {
  if (!color.startsWith('#')) return color;
  const n = Number.parseInt(color.slice(1), 16);
  const r = Math.max(0, Math.min(255, ((n >> 16) & 255) + amount));
  const g = Math.max(0, Math.min(255, ((n >> 8) & 255) + amount));
  const b = Math.max(0, Math.min(255, (n & 255) + amount));
  return `rgb(${r} ${g} ${b})`;
}

function blockKey(b: { x: number; y: number; z: number }) {
  return `${b.x},${b.y},${b.z}`;
}

function IsometricView({
  blueprint, visibleMaterials, selectedLayer, selected, onSelectBlock, yaw, zoom, pan, showGrid, showAxes, showTerrain,
  guide,
}: {
  blueprint: Blueprint;
  visibleMaterials: Set<string>;
  selectedLayer: number | null;
  selected?: BlueprintBlock | null;
  onSelectBlock?: (block: BlueprintBlock | null) => void;
  yaw: number;
  zoom: number;
  pan: { x: number; y: number };
  showGrid: boolean;
  showAxes: boolean;
  showTerrain: boolean;
  guide?: GuideHighlight | null;
}) {
  const { width, height, depth } = blueprint.dimensions;
  const unit = Math.max(6, Math.min(22, 460 / Math.max(width + depth, height * 1.35, 1))) * zoom;
  const half = unit / 2;
  const rad = (yaw * Math.PI) / 180;
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  const cx = width / 2;
  const cz = depth / 2;

  const rotate = (x: number, y: number, z: number) => {
    const dx = x - cx;
    const dz = z - cz;
    return { rx: dx * cos - dz * sin, ry: y, rz: dx * sin + dz * cos };
  };
  const project = (x: number, y: number, z: number) => {
    const p = rotate(x, y, z);
    return { x: (p.rx - p.rz) * half, y: (p.rx + p.rz) * half - p.ry * unit };
  };

  const selectedKey = selected ? blockKey(selected) : '';
  const blocks = useMemo(() => blueprint.blocks
    .filter((b) => visibleMaterials.has(b.material_id))
    .filter((b) => selectedLayer === null || b.y === selectedLayer)
    .filter((b) => {
      if (!guide) return true;
      const k = blockWorldKey(blueprint, b);
      return guide.newKeys.has(k) || guide.doneKeys.has(k);
    })
    .slice()
    .sort((a, b) => {
      const pa = rotate(a.x + 0.5, a.y + 0.5, a.z + 0.5);
      const pb = rotate(b.x + 0.5, b.y + 0.5, b.z + 0.5);
      return (pa.rx + pa.rz + pa.ry * 0.001) - (pb.rx + pb.rz + pb.ry * 0.001);
    }), [blueprint.blocks, visibleMaterials, selectedLayer, cos, sin, width, depth]);

  const pad = unit * 2.2;
  const corners = [
    project(0, 0, 0), project(width, 0, 0), project(0, 0, depth), project(width, 0, depth),
    project(0, height, 0), project(width, height, 0), project(0, height, depth), project(width, height, depth),
  ];
  const minX = Math.min(...corners.map((p) => p.x)) - pad;
  const maxX = Math.max(...corners.map((p) => p.x)) + pad;
  const minY = Math.min(...corners.map((p) => p.y)) - pad;
  const maxY = Math.max(...corners.map((p) => p.y)) + pad;
  const vw = Math.max(220, maxX - minX);
  const vh = Math.max(200, maxY - minY);
  const toSvg = (p: { x: number; y: number }) => `${p.x - minX + pan.x},${p.y - minY + pan.y}`;
  const gridLines: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
  if (showGrid) {
    for (let x = 0; x <= width; x += 1) {
      const a = project(x, 0, 0);
      const b = project(x, 0, depth);
      gridLines.push({ x1: a.x - minX + pan.x, y1: a.y - minY + pan.y, x2: b.x - minX + pan.x, y2: b.y - minY + pan.y });
    }
    for (let z = 0; z <= depth; z += 1) {
      const a = project(0, 0, z);
      const b = project(width, 0, z);
      gridLines.push({ x1: a.x - minX + pan.x, y1: a.y - minY + pan.y, x2: b.x - minX + pan.x, y2: b.y - minY + pan.y });
    }
  }
  const terrainFill = showTerrain && blueprint.terrain_changes?.fill?.length
    ? new Set(blueprint.terrain_changes.fill.map((c) => `${Math.round(c.x)},${Math.round(c.y)},${Math.round(c.z)}`))
    : new Set<string>();
  const terrainCut = showTerrain && blueprint.terrain_changes?.excavate?.length
    ? new Set(blueprint.terrain_changes.excavate.map((c) => `${Math.round(c.x)},${Math.round(c.y)},${Math.round(c.z)}`))
    : new Set<string>();
  const origin = blueprint.origin || { x: 0, y: 0, z: 0 };
  const worldKey = (wx: number, wy: number, wz: number) => `${Math.round(wx)},${Math.round(wy)},${Math.round(wz)}`;

  return (
    <svg
      viewBox={`0 0 ${vw} ${vh}`}
      role="img"
      aria-label="Interactive isometric voxel blueprint preview"
      className="h-full w-full touch-none select-none"
      onContextMenu={(e) => e.preventDefault()}
      onWheel={(e) => {
        // Zoom is controlled by the toolbar buttons; the wheel scrolls the page.
        void e;
      }}
      onDoubleClick={() => onSelectBlock?.(null)}
    >
      <defs>
        <pattern id="bp-grid" width={Math.max(8, unit)} height={Math.max(8, unit)} patternUnits="userSpaceOnUse">
          <path d={`M ${unit} 0 L 0 0 0 ${unit}`} fill="none" stroke="currentColor" strokeOpacity=".07" strokeWidth=".5" />
        </pattern>
      </defs>
      <rect x="0" y="0" width="100%" height="100%" fill="url(#bp-grid)" />
      {showGrid && <g stroke="#5eead4" strokeOpacity=".2" strokeWidth=".7">
        {gridLines.map((l, i) => <line key={i} x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} />)}
      </g>}
      {showAxes && (() => {
        const o = project(0, 0, 0);
        const px = project(Math.max(2, width * 0.25), 0, 0);
        const py = project(0, Math.max(2, height * 0.25), 0);
        const pz = project(0, 0, Math.max(2, depth * 0.25));
        return <g fontSize={Math.max(8, unit * 0.55)} fontFamily="monospace" fontWeight="700">
          <line x1={o.x - minX + pan.x} y1={o.y - minY + pan.y} x2={px.x - minX + pan.x} y2={px.y - minY + pan.y} stroke="#ff3547" strokeWidth="2" />
          <line x1={o.x - minX + pan.x} y1={o.y - minY + pan.y} x2={py.x - minX + pan.x} y2={py.y - minY + pan.y} stroke="#5eead4" strokeWidth="2" />
          <line x1={o.x - minX + pan.x} y1={o.y - minY + pan.y} x2={pz.x - minX + pan.x} y2={pz.y - minY + pan.y} stroke="#60a5fa" strokeWidth="2" />
          <text x={px.x - minX + pan.x + 3} y={px.y - minY + pan.y + 3} fill="#ff7a85">X</text>
          <text x={py.x - minX + pan.x + 3} y={py.y - minY + pan.y - 3} fill="#5eead4">Y</text>
          <text x={pz.x - minX + pan.x + 3} y={pz.y - minY + pan.y + 3} fill="#93c5fd">Z</text>
        </g>;
      })()}
      {blocks.map((b) => {
        const base = colorFor(b.material_id);
        const ws = b.world || { x: origin.x + b.x, y: origin.y + b.y, z: origin.z + b.z };
        const isSel = blockKey(b) === selectedKey;
        const wKey = worldKey(ws.x, ws.y, ws.z);
        const isNew = !!guide && guide.newKeys.has(wKey);
        const isDone = !!guide && guide.doneKeys.has(wKey);
        const isFill = terrainFill.has(wKey) || b.phase === 'phase_terrain';
        const isCut = terrainCut.has(wKey);
        const { x, y, z } = b;
        const top = [project(x, y + 1, z), project(x + 1, y + 1, z), project(x + 1, y + 1, z + 1), project(x, y + 1, z + 1)];
        const left = [project(x, y, z + 1), project(x, y + 1, z + 1), project(x + 1, y + 1, z + 1), project(x + 1, y, z + 1)];
        const right = [project(x + 1, y, z), project(x + 1, y + 1, z), project(x + 1, y + 1, z + 1), project(x + 1, y, z + 1)];
        const guideStroke = isNew ? '#5eead4' : isCut ? '#ff3547' : isFill ? '#f2bd58' : '#151922';
        const faceOpacity = guide ? (isNew ? 1 : isDone ? 0.5 : 1) : 1;
        return (
          <g
            key={blockKey(b)}
            opacity={(b.confidence !== undefined && b.confidence < 0.5 ? 0.4 : 1) * faceOpacity}
            onClick={(e) => { e.stopPropagation(); onSelectBlock?.(b); }}
            style={{ cursor: onSelectBlock ? 'pointer' : 'default' }}
          >
            <polygon points={left.map(toSvg).join(' ')} fill={shade(base, -28)} stroke={isSel ? '#fff' : guideStroke} strokeOpacity={isSel || isNew || isCut || isFill ? 1 : 0.42} strokeWidth={isSel ? 1.5 : isNew ? 1.4 : 0.6} />
            <polygon points={right.map(toSvg).join(' ')} fill={shade(base, -45)} stroke={isSel ? '#fff' : isNew ? '#5eead4' : '#151922'} strokeOpacity={isSel || isNew ? 1 : 0.42} strokeWidth={isSel ? 1.5 : isNew ? 1.4 : 0.6} />
            <polygon points={top.map(toSvg).join(' ')} fill={base} stroke={isSel ? '#fff' : guideStroke} strokeOpacity={isSel || isNew || isCut || isFill ? 1 : 0.45} strokeWidth={isSel ? 2 : isNew ? 2 : 0.6} />
          </g>
        );
      })}
      {blocks.length === 0 && <text x="50%" y="50%" textAnchor="middle" fill="#8b93a7" fontSize="12">No visible blocks in this filter</text>}
    </svg>
  );
}

function PaletteLegend({ blueprint, hiddenMaterials, toggleMaterial }: {
  blueprint: Blueprint;
  hiddenMaterials: Set<string>;
  toggleMaterial: (id: string) => void;
}) {
  return (
    <div className="max-h-44 space-y-0.5 overflow-y-auto pr-1">
      {blueprint.material_totals.map((m) => (
        <label key={m.material_id} className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs hover:bg-ink-800">
          <input type="checkbox" checked={!hiddenMaterials.has(m.material_id)} onChange={() => toggleMaterial(m.material_id)} aria-label={`Show ${materialLabel(m.material_id)}`} />
          <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: colorFor(m.material_id) }} />
          <span className="min-w-0 flex-1 truncate">{materialLabel(m.material_id)}</span>
          <span className="tabular-nums text-ink-300">{m.count}</span>
        </label>
      ))}
    </div>
  );
}

function TopView({
  blueprint, visibleMaterials, layer, selected, onSelectBlock, showTerrain, guide,
}: {
  blueprint: Blueprint;
  visibleMaterials: Set<string>;
  layer: number;
  selected?: BlueprintBlock | null;
  onSelectBlock?: (block: BlueprintBlock | null) => void;
  showTerrain: boolean;
  guide?: GuideHighlight | null;
}) {
  const { width, depth } = blueprint.dimensions;
  const cell = Math.max(12, Math.min(34, 560 / Math.max(width, depth, 1)));
  const blocks = new Map(blueprint.blocks
    .filter((b) => b.y === layer && visibleMaterials.has(b.material_id))
    .filter((b) => {
      if (!guide) return true;
      const k = blockWorldKey(blueprint, b);
      return guide.newKeys.has(k) || guide.doneKeys.has(k);
    })
    .map((b) => [`${b.x},${b.z}`, b]));
  const pad = 26;
  const selectedKey = selected ? blockKey(selected) : '';
  const origin = blueprint.origin || { x: 0, y: 0, z: 0 };
  const terrainFill = new Set((blueprint.terrain_changes?.fill || []).map((c) => `${Math.round(c.x)},${Math.round(c.z)}`));
  const terrainCut = new Set((blueprint.terrain_changes?.excavate || []).map((c) => `${Math.round(c.x)},${Math.round(c.z)}`));
  const terrainX = blueprint.terrain?.footprint_origin?.x ?? origin.x;
  const terrainZ = blueprint.terrain?.footprint_origin?.z ?? origin.z;
  return (
    <svg viewBox={`0 0 ${width * cell + pad * 2} ${depth * cell + pad * 2}`} role="img" aria-label={`Top-down floor plan, layer ${layer}`} className="h-full w-full max-h-[520px] select-none">
      <text x={pad} y={12} fill="#8b93a7" fontSize="9" fontFamily="monospace">Z ↓ / X → · layer Y={layer}</text>
      {Array.from({ length: depth }, (_, z) => Array.from({ length: width }, (_, x) => {
        const block = blocks.get(`${x},${z}`);
        const isSel = block ? blockKey(block) === selectedKey : false;
        const bKey = block ? blockWorldKey(blueprint, block) : '';
        const isNew = !!guide && !!block && guide.newKeys.has(bKey);
        const isDone = !!guide && !!block && guide.doneKeys.has(bKey);
        const wx = Math.round(origin.x + x);
        const wz = Math.round(origin.z + z);
        const cut = showTerrain && terrainCut.has(`${wx},${wz}`);
        const fill = showTerrain && terrainFill.has(`${wx},${wz}`);
        return (
          <g key={`${x},${z}`} onClick={() => onSelectBlock?.(block || null)} style={{ cursor: block ? 'pointer' : 'default' }}>
            <rect x={pad + x * cell} y={pad + z * cell} width={cell - 1} height={cell - 1} rx="1.5"
              fill={block ? colorFor(block.material_id) : cut ? 'rgba(255,53,71,.22)' : fill ? 'rgba(242,189,88,.16)' : 'transparent'}
              opacity={isDone ? 0.55 : 1}
              stroke={isSel ? '#fff' : isNew ? '#5eead4' : block ? '#151922' : 'currentColor'}
              strokeOpacity={isSel || isNew ? 1 : block ? 0.5 : 0.22} strokeWidth={isSel || isNew ? 2 : 0.6} />
            {block && cell >= 20 && <text x={pad + x * cell + cell / 2} y={pad + z * cell + cell / 2 + 3} textAnchor="middle" fontSize="7" fill="#fff" opacity=".85" fontFamily="monospace">{x},{z}</text>}
          </g>
        );
      }))}
      <text x={pad + width * cell + 4} y={pad + 6} fill="#8b93a7" fontSize="9" fontFamily="monospace">front →</text>
    </svg>
  );
}

function ElevationView({
  blueprint, visibleMaterials, side, selected, onSelectBlock, guide,
}: {
  blueprint: Blueprint;
  visibleMaterials: Set<string>;
  side: 'front' | 'side';
  selected?: BlueprintBlock | null;
  onSelectBlock?: (block: BlueprintBlock | null) => void;
  guide?: GuideHighlight | null;
}) {
  const { width, height, depth } = blueprint.dimensions;
  const horizontal = side === 'front' ? width : depth;
  const cell = Math.max(12, Math.min(32, 560 / Math.max(horizontal, height, 1)));
  const pad = 26;
  const selectedKey = selected ? blockKey(selected) : '';
  const cells = new Map<string, BlueprintBlock>();
  for (const b of blueprint.blocks) {
    if (!visibleMaterials.has(b.material_id)) continue;
    if (guide) {
      const gk = blockWorldKey(blueprint, b);
      if (!guide.newKeys.has(gk) && !guide.doneKeys.has(gk)) continue;
    }
    const h = side === 'front' ? b.x : b.z;
    const key = `${h},${b.y}`;
    const prev = cells.get(key);
    const depthRank = side === 'front' ? b.z : b.x;
    const prevRank = prev ? (side === 'front' ? prev.z : prev.x) : -Infinity;
    if (!prev || depthRank > prevRank) cells.set(key, b);
  }
  return (
    <svg viewBox={`0 0 ${horizontal * cell + pad * 2} ${height * cell + pad * 2}`} role="img" aria-label={`${side} elevation`} className="h-full w-full max-h-[520px] select-none">
      <text x={pad} y={12} fill="#8b93a7" fontSize="9" fontFamily="monospace">{side === 'front' ? 'Front elevation · X → / Y ↑' : 'Side elevation · Z → / Y ↑'}</text>
      {Array.from({ length: height }, (_, row) => {
        const y = height - 1 - row;
        return Array.from({ length: horizontal }, (_, h) => {
          const b = cells.get(`${h},${y}`);
          const isSel = b ? blockKey(b) === selectedKey : false;
          const bKey = b ? blockWorldKey(blueprint, b) : '';
          const isNew = !!guide && !!b && guide.newKeys.has(bKey);
          const isDone = !!guide && !!b && guide.doneKeys.has(bKey);
          return (
            <rect key={`${h},${y}`} x={pad + h * cell} y={pad + row * cell} width={cell - 1} height={cell - 1} rx="1.5"
              fill={b ? colorFor(b.material_id) : 'transparent'} opacity={isDone ? 0.55 : 1} stroke={isSel ? '#fff' : isNew ? '#5eead4' : 'currentColor'}
              strokeOpacity={isSel || isNew ? 1 : b ? 0.25 : 0.12} strokeWidth={isSel || isNew ? 2 : 0.6}
              style={{ cursor: b ? 'pointer' : 'default' }} onClick={() => onSelectBlock?.(b || null)} />
          );
        });
      })}
    </svg>
  );
}

export default function BlueprintPreview({ blueprint, className = '', selected = null, onSelectBlock, guide = null }: Props) {
  const [view, setView] = useState<BlueprintView>('3d');
  const [yaw, setYaw] = useState(35);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [showGrid, setShowGrid] = useState(true);
  const [showAxes, setShowAxes] = useState(true);
  const [showTerrain, setShowTerrain] = useState(true);
  const [layer, setLayer] = useState(0);
  const [onlyLayer, setOnlyLayer] = useState(false);
  const [hiddenMaterials, setHiddenMaterials] = useState<Set<string>>(new Set());
  const dragRef = useRef<{ x: number; y: number; yaw: number; pan: { x: number; y: number }; moved: boolean; mode: 'rotate' | 'pan' } | null>(null);
  const visibleMaterials = useMemo(
    () => new Set(blueprint.material_totals.map((m) => m.material_id).filter((m) => !hiddenMaterials.has(m)),
    ),
    [blueprint.material_totals, hiddenMaterials],
  );
  const maxLayer = Math.max(0, blueprint.dimensions.height - 1);
  useEffect(() => {
    if (guide && guide.layer !== undefined) setLayer(Math.min(Math.max(0, guide.layer), maxLayer));
  }, [guide?.layer, guide?.label, maxLayer]);
  const safeLayer = Math.min(layer, maxLayer);
  const toggleMaterial = (id: string) => setHiddenMaterials((old) => {
    const next = new Set(old);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });
  const viewButton = (id: BlueprintView, label: string) => (
    <button type="button" key={id} onClick={() => setView(id)} aria-pressed={view === id}
      className={`rounded-md px-2.5 py-1 text-[11px] font-medium ${view === id ? 'bg-mcb-500 text-white' : 'text-ink-300 hover:bg-ink-800'}`}>{label}</button>
  );
  const selectedLayer = onlyLayer ? safeLayer : null;

  return (
    <section className={`overflow-hidden rounded-xl border border-ink-700 bg-ink-900 text-ink-100 ${className}`} aria-label="Blueprint preview and editor">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-ink-700 px-3 py-2.5">
        <div className="min-w-0">
          <div className="text-[11px] font-semibold uppercase tracking-[.18em] text-mcb-400">
            Voxel blueprint · v{blueprint.version} · {blueprint.construction_mode === 'terrain' ? 'terrain-adaptive' : 'exact'} · front {blueprint.orientation}
          </div>
          <h3 className="mt-0.5 text-sm font-semibold text-white">
            {blueprint.dimensions.width} × {blueprint.dimensions.height} × {blueprint.dimensions.depth} blocks · {blueprint.blocks.length} voxels
          </h3>
          {guide && (
            <div className="mt-1 inline-flex flex-wrap items-center gap-2 rounded border border-signal/30 bg-signal/10 px-2 py-0.5 text-[10px] text-teal-100">
              <span className="font-semibold">Guide · {guide.label || 'current step'}</span>
              <span className="inline-flex items-center gap-1"><span className="h-2 w-2 rounded-sm bg-signal" /> {guide.newKeys.size} new</span>
              <span className="text-teal-200/70">completed: {guide.doneKeys.size} (dimmed)</span>
            </div>
          )}
        </div>
        <div className="flex flex-wrap rounded-lg border border-ink-700 p-1" role="group" aria-label="Blueprint view">
          {viewButton('3d', '3D orbit')}
          {viewButton('top', 'Top plan')}
          {viewButton('front', 'Front')}
          {viewButton('side', 'Side')}
        </div>
      </header>
      <div className="grid gap-0 lg:grid-cols-[minmax(0,1fr)_236px]">
        <div className="min-h-[360px] bg-[#111821] p-2">
          {view === '3d' && (
            <div className="flex h-full flex-col">
              <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setYaw((v) => v - 45)} title="Orbit left">⟲</button>
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setYaw((v) => v + 45)} title="Orbit right">⟳</button>
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setYaw(35)} title="Reset rotation">Reset view</button>
                <span className="mx-1 h-4 w-px bg-ink-700" />
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setZoom((z) => Math.max(0.5, Math.round((z - 0.15) * 100) / 100))} aria-label="Zoom out">−</button>
                <span className="w-10 text-center font-mono text-ink-300">{Math.round(zoom * 100)}%</span>
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setZoom((z) => Math.min(2.6, Math.round((z + 0.15) * 100) / 100))} aria-label="Zoom in">+</button>
                <button type="button" className="btn btn-sm btn-ghost" onClick={() => setPan({ x: 0, y: 0 })}>Center</button>
                <span className="mx-1 h-4 w-px bg-ink-700" />
                <label className="flex items-center gap-1 text-ink-300"><input type="checkbox" checked={showGrid} onChange={(e) => setShowGrid(e.target.checked)} /> Grid</label>
                <label className="flex items-center gap-1 text-ink-300"><input type="checkbox" checked={showAxes} onChange={(e) => setShowAxes(e.target.checked)} /> Axes</label>
                <label className="flex items-center gap-1 text-ink-300"><input type="checkbox" checked={showTerrain} onChange={(e) => setShowTerrain(e.target.checked)} /> Terrain</label>
                <label className="flex items-center gap-1 text-ink-300"><input type="checkbox" checked={onlyLayer} onChange={(e) => setOnlyLayer(e.target.checked)} /> Only layer</label>
                {onlyLayer && <input aria-label="Visible layer" type="range" min={0} max={maxLayer} value={safeLayer} onChange={(e) => setLayer(Number(e.target.value))} className="w-24" />}
                {onlyLayer && <span className="font-mono text-ink-300">Y={safeLayer}</span>}
              </div>
              <div
                className="min-h-[300px] flex-1 cursor-grab active:cursor-grabbing"
                onPointerDown={(e) => {
                  (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
                  dragRef.current = {
                    x: e.clientX, y: e.clientY, yaw, pan,
                    moved: false, mode: e.shiftKey || e.button === 2 || e.button === 1 ? 'pan' : 'rotate',
                  };
                }}
                onPointerMove={(e) => {
                  const d = dragRef.current;
                  if (!d) return;
                  const dx = e.clientX - d.x;
                  const dy = e.clientY - d.y;
                  if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
                  if (d.mode === 'rotate') setYaw(Math.round((d.yaw + dx * 0.65) * 10) / 10);
                  else setPan({ x: d.pan.x + dx, y: d.pan.y + dy });
                }}
                onPointerUp={() => { dragRef.current = null; }}
                onPointerCancel={() => { dragRef.current = null; }}
              >
                <IsometricView
                  blueprint={blueprint}
                  visibleMaterials={visibleMaterials}
                  selectedLayer={selectedLayer}
                  selected={selected}
                  onSelectBlock={(b) => { if (!dragRef.current?.moved) onSelectBlock?.(b); }}
                  yaw={yaw} zoom={zoom} pan={pan} showGrid={showGrid} showAxes={showAxes} showTerrain={showTerrain}
                  guide={guide}
                />
              </div>
              <div className="mt-1 text-[10px] text-ink-500">Drag to orbit · Shift+drag to pan · click a block to select · double-click empty space to clear. Wheel scrolls the page.</div>
            </div>
          )}
          {view === 'top' && (
            <div className="flex h-full flex-col">
              <div className="mb-2 flex flex-wrap items-center gap-3 text-xs text-ink-300">
                <span>Layer Y={safeLayer}</span>
                <span>{blueprint.blocks.filter((b) => b.y === safeLayer).length} blocks</span>
                <input aria-label="Select layer for top view" type="range" min={0} max={maxLayer} value={safeLayer} onChange={(e) => setLayer(Number(e.target.value))} className="min-w-[140px] flex-1" />
                <label className="flex items-center gap-1"><input type="checkbox" checked={showTerrain} onChange={(e) => setShowTerrain(e.target.checked)} /> Show terrain changes</label>
              </div>
              <div className="min-h-[300px] flex-1"><TopView blueprint={blueprint} visibleMaterials={visibleMaterials} layer={safeLayer} selected={selected} onSelectBlock={onSelectBlock} showTerrain={showTerrain} guide={guide} /></div>
            </div>
          )}
          {(view === 'front' || view === 'side') && (
            <div className="min-h-[300px]"><ElevationView blueprint={blueprint} visibleMaterials={visibleMaterials} side={view} selected={selected} onSelectBlock={onSelectBlock} guide={guide} /></div>
          )}
        </div>
        <aside className="space-y-3 border-t border-ink-700 p-3 lg:border-l lg:border-t-0">
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-lg bg-ink-850 p-2"><div className="text-[10px] uppercase tracking-wider text-ink-400">Blocks</div><div className="mt-0.5 text-base font-bold text-white">{blueprint.blocks.length.toLocaleString()}</div></div>
            <div className="rounded-lg bg-ink-850 p-2"><div className="text-[10px] uppercase tracking-wider text-ink-400">Materials</div><div className="mt-0.5 text-base font-bold text-white">{blueprint.material_totals.length}</div></div>
          </div>
          <div>
            <div className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-ink-300">Material visibility</div>
            <PaletteLegend blueprint={blueprint} hiddenMaterials={hiddenMaterials} toggleMaterial={toggleMaterial} />
          </div>
          <div className="rounded-lg bg-ink-850 p-2 text-[11px] leading-relaxed text-ink-300">
            <div className="font-semibold text-white">Origin / front</div>
            <div className="mt-0.5 font-mono">X {blueprint.origin.x} · Y {blueprint.origin.y} · Z {blueprint.origin.z}</div>
            <div className="font-mono">front: {blueprint.orientation}</div>
            {blueprint.bounds && <div className="mt-1 font-mono text-[10px] text-ink-400">X {blueprint.bounds.x.min}..{blueprint.bounds.x.max} · Y {blueprint.bounds.y.min}..{blueprint.bounds.y.max} · Z {blueprint.bounds.z.min}..{blueprint.bounds.z.max}</div>}
          </div>
          {blueprint.terrain && (
            <div className="rounded-lg border border-sky-700/40 bg-sky-950/20 p-2 text-[11px] text-sky-100">
              <div className="font-semibold">Terrain adaptation</div>
              <div className="mt-0.5">Floor Y={blueprint.terrain.floor_y} · ground {blueprint.terrain.min_ground}..{blueprint.terrain.max_ground}</div>
              <div>Fill {blueprint.terrain.fill_blocks ?? 0} · Cut {blueprint.terrain.excavate_blocks ?? 0} · {blueprint.terrain.strategy}</div>
            </div>
          )}
          {(blueprint.uncertainties || []).length > 0 && (
            <div className="rounded-lg border border-amber-700/50 bg-amber-950/30 p-2">
              <div className="mb-1 text-xs font-semibold text-amber-300">Inferred / uncertain</div>
              <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-amber-100/80">
                {(blueprint.uncertainties || []).slice(0, 8).map((item, i) => <li key={i}>{item}</li>)}
              </ul>
            </div>
          )}
          {(blueprint.warnings || []).length > 0 && (
            <div className="rounded-lg border border-ink-600 bg-ink-850 p-2">
              <div className="mb-1 text-xs font-semibold text-ink-200">Warnings</div>
              <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-ink-300">
                {(blueprint.warnings || []).slice(0, 8).map((item, i) => <li key={i}>{item}</li>)}
              </ul>
            </div>
          )}
          <div className="text-[10px] leading-relaxed text-ink-500">Preview renders the actual validated voxel data. It is not a Minecraft world screenshot.</div>
        </aside>
      </div>
    </section>
  );
}
