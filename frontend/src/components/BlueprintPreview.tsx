import React, { useMemo, useState } from 'react';
import type { Blueprint, BlueprintBlock, BlueprintView } from '../blueprint';

type Props = {
  blueprint: Blueprint;
  className?: string;
};

const MATERIAL_COLORS: Record<string, string> = {
  stone_bricks: '#8a8d91',
  cobblestone: '#777b80',
  deepslate_bricks: '#4f535b',
  oak_planks: '#b58a50',
  spruce_planks: '#795638',
  dark_oak_planks: '#4d3528',
  dark_oak_log: '#60452e',
  oak_log: '#a17a49',
  glass: '#9ed9e8',
  white_concrete: '#e4e4df',
  quartz_block: '#e8e2d5',
  red_concrete: '#a63836',
  black_concrete: '#292a30',
  lantern: '#f2bd58',
  glowstone: '#e6c56b',
};

function colorFor(material: string): string {
  if (MATERIAL_COLORS[material]) return MATERIAL_COLORS[material];
  let hash = 0;
  for (let i = 0; i < material.length; i += 1) hash = (hash * 31 + material.charCodeAt(i)) | 0;
  const hue = Math.abs(hash) % 360;
  return `hsl(${hue} 28% 58%)`;
}

function shade(hexOrCss: string, amount: number): string {
  if (!hexOrCss.startsWith('#')) return hexOrCss;
  const n = Number.parseInt(hexOrCss.slice(1), 16);
  const r = Math.max(0, Math.min(255, ((n >> 16) & 255) + amount));
  const g = Math.max(0, Math.min(255, ((n >> 8) & 255) + amount));
  const b = Math.max(0, Math.min(255, (n & 255) + amount));
  return `rgb(${r} ${g} ${b})`;
}

function materialLabel(id: string): string {
  return id.replace(/^minecraft:/, '').replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function IsometricView({ blueprint, visibleMaterials, selectedLayer }: {
  blueprint: Blueprint;
  visibleMaterials: Set<string>;
  selectedLayer: number | null;
}) {
  const { width, height, depth } = blueprint.dimensions;
  const unit = Math.max(5, Math.min(18, 680 / Math.max(width + depth, height * 1.2, 1)));
  const half = unit / 2;
  const project = (x: number, y: number, z: number) => ({
    x: (x - z) * half,
    y: (x + z) * half - y * unit,
  });
  const blocks = useMemo(() => blueprint.blocks
    .filter((b) => visibleMaterials.has(b.material_id))
    .filter((b) => selectedLayer === null || b.y === selectedLayer)
    .slice()
    .sort((a, b) => (a.x + a.z + a.y) - (b.x + b.z + b.y)), [blueprint.blocks, visibleMaterials, selectedLayer]);
  const points = blocks.flatMap((b) => {
    const p = project(b.x, b.y, b.z);
    return [p, project(b.x + 1, b.y, b.z), project(b.x, b.y, b.z + 1), project(b.x + 1, b.y + 1, b.z + 1)];
  });
  const minX = points.length ? Math.min(...points.map((p) => p.x)) : 0;
  const maxX = points.length ? Math.max(...points.map((p) => p.x)) : width * half;
  const minY = points.length ? Math.min(...points.map((p) => p.y)) : 0;
  const maxY = points.length ? Math.max(...points.map((p) => p.y)) : height * unit;
  const pad = unit * 2;
  const toSvg = (p: { x: number; y: number }) => `${p.x - minX + pad},${p.y - minY + pad}`;
  return (
    <svg viewBox={`0 0 ${Math.max(100, maxX - minX + pad * 2)} ${Math.max(100, maxY - minY + pad * 2)}`} role="img" aria-label="Isometric Minecraft block blueprint" className="h-full w-full">
      <defs><pattern id="blueprint-grid" width={unit} height={unit} patternUnits="userSpaceOnUse"><path d={`M ${unit} 0 L 0 0 0 ${unit}`} fill="none" stroke="currentColor" strokeOpacity=".08" strokeWidth=".5" /></pattern></defs>
      <rect width="100%" height="100%" fill="url(#blueprint-grid)" />
      {blocks.map((b: BlueprintBlock) => {
        const base = colorFor(b.material_id);
        const top = [project(b.x, b.y + 1, b.z), project(b.x + 1, b.y + 1, b.z), project(b.x + 1, b.y + 1, b.z + 1), project(b.x, b.y + 1, b.z + 1)];
        const left = [project(b.x, b.y, b.z + 1), project(b.x, b.y + 1, b.z + 1), project(b.x + 1, b.y + 1, b.z + 1), project(b.x + 1, b.y, b.z + 1)];
        const right = [project(b.x + 1, b.y, b.z), project(b.x + 1, b.y + 1, b.z), project(b.x + 1, b.y + 1, b.z + 1), project(b.x + 1, b.y, b.z + 1)];
        const opacity = b.confidence !== undefined && b.confidence < 0.5 ? 0.45 : 1;
        return <g key={`${b.x},${b.y},${b.z}`} opacity={opacity}>
          <polygon points={left.map(toSvg).join(' ')} fill={shade(base, -28)} stroke="#151922" strokeOpacity=".42" strokeWidth=".6" />
          <polygon points={right.map(toSvg).join(' ')} fill={shade(base, -45)} stroke="#151922" strokeOpacity=".42" strokeWidth=".6" />
          <polygon points={top.map(toSvg).join(' ')} fill={base} stroke="#151922" strokeOpacity=".45" strokeWidth=".6" />
        </g>;
      })}
    </svg>
  );
}

function LayerView({ blueprint, layer, visibleMaterials }: {
  blueprint: Blueprint;
  layer: number;
  visibleMaterials: Set<string>;
}) {
  const { width, depth } = blueprint.dimensions;
  const cell = Math.max(9, Math.min(24, 480 / Math.max(width, depth, 1)));
  const blocks = new Map(blueprint.blocks.filter((b) => b.y === layer && visibleMaterials.has(b.material_id)).map((b) => [`${b.x},${b.z}`, b]));
  return (
    <svg viewBox={`0 0 ${width * cell + 30} ${depth * cell + 30}`} role="img" aria-label={`Blueprint layer ${layer}, top-down view`} className="h-full w-full">
      {Array.from({ length: depth }, (_, z) => Array.from({ length: width }, (_, x) => {
        const block = blocks.get(`${x},${z}`);
        return <rect key={`${x},${z}`} x={15 + x * cell} y={15 + z * cell} width={cell - 1} height={cell - 1} rx="1" fill={block ? colorFor(block.material_id) : 'transparent'} stroke="currentColor" strokeOpacity=".24" strokeWidth=".6" />;
      }))}
    </svg>
  );
}

export default function BlueprintPreview({ blueprint, className = '' }: Props) {
  const [view, setView] = useState<BlueprintView>('isometric');
  const [layer, setLayer] = useState(blueprint.dimensions.height - 1);
  const [hiddenMaterials, setHiddenMaterials] = useState<Set<string>>(new Set());
  const visibleMaterials = useMemo(() => new Set(blueprint.material_totals.map((m) => m.material_id).filter((m) => !hiddenMaterials.has(m))), [blueprint.material_totals, hiddenMaterials]);
  const totalBlocks = blueprint.blocks.length;
  const layers = [...blueprint.layers].sort((a, b) => a.y - b.y);
  const toggleMaterial = (id: string) => setHiddenMaterials((old) => {
    const next = new Set(old);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  return (
    <section className={`overflow-hidden rounded-xl border border-ink-700 bg-ink-900 text-ink-100 ${className}`} aria-label="Blueprint preview">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-ink-700 px-4 py-3">
        <div>
          <div className="text-xs font-semibold uppercase tracking-[.18em] text-mcb-400">Build blueprint · v{blueprint.version}</div>
          <h3 className="mt-1 text-sm font-semibold text-white">{blueprint.dimensions.width} × {blueprint.dimensions.height} × {blueprint.dimensions.depth} blocks</h3>
        </div>
        <div className="flex rounded-lg border border-ink-700 p-1" role="group" aria-label="Blueprint view">
          <button type="button" onClick={() => setView('isometric')} className={`rounded-md px-3 py-1.5 text-xs ${view === 'isometric' ? 'bg-mcb-500 text-white' : 'text-ink-300 hover:bg-ink-800'}`}>3D Preview</button>
          <button type="button" onClick={() => setView('layer')} className={`rounded-md px-3 py-1.5 text-xs ${view === 'layer' ? 'bg-mcb-500 text-white' : 'text-ink-300 hover:bg-ink-800'}`}>Layer map</button>
        </div>
      </header>
      <div className="grid gap-0 lg:grid-cols-[minmax(0,1fr)_240px]">
        <div className="min-h-[320px] bg-[#111821] p-3">
          {view === 'isometric' ? <IsometricView blueprint={blueprint} visibleMaterials={visibleMaterials} selectedLayer={null} /> : (
            <div className="flex h-full flex-col">
              <div className="mb-2 flex items-center justify-between gap-3 text-xs text-ink-300"><span>Layer Y={layer}</span><span>{layers.find((l) => l.y === layer)?.block_count ?? blueprint.blocks.filter((b) => b.y === layer).length} blocks</span></div>
              <div className="min-h-[260px] flex-1"><LayerView blueprint={blueprint} layer={layer} visibleMaterials={visibleMaterials} /></div>
              <label className="mt-3 flex items-center gap-3 text-xs text-ink-300">Vertical layer
                <input aria-label="Select vertical layer" type="range" min={0} max={Math.max(0, blueprint.dimensions.height - 1)} value={Math.min(layer, blueprint.dimensions.height - 1)} onChange={(e) => setLayer(Number(e.target.value))} className="min-w-0 flex-1" />
              </label>
            </div>
          )}
        </div>
        <aside className="space-y-3 border-t border-ink-700 p-3 lg:border-l lg:border-t-0">
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-lg bg-ink-850 p-2"><div className="text-[10px] uppercase tracking-wider text-ink-400">Blocks</div><div className="mt-1 text-lg font-bold text-white">{totalBlocks.toLocaleString()}</div></div>
            <div className="rounded-lg bg-ink-850 p-2"><div className="text-[10px] uppercase tracking-wider text-ink-400">Materials</div><div className="mt-1 text-lg font-bold text-white">{blueprint.material_totals.length}</div></div>
          </div>
          <div>
            <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-ink-300">Material legend</div>
            <div className="max-h-48 space-y-1 overflow-y-auto">
              {blueprint.material_totals.map((m) => <label key={m.material_id} className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 text-xs hover:bg-ink-800">
                <input type="checkbox" checked={!hiddenMaterials.has(m.material_id)} onChange={() => toggleMaterial(m.material_id)} />
                <span className="h-3 w-3 shrink-0 rounded-sm" style={{ background: colorFor(m.material_id) }} />
                <span className="min-w-0 flex-1 truncate">{materialLabel(m.material_id)}</span><span className="tabular-nums text-ink-300">{m.count}</span>
              </label>)}
            </div>
          </div>
          {blueprint.uncertainties.length > 0 && <div className="rounded-lg border border-amber-700/50 bg-amber-950/30 p-2">
            <div className="mb-1 text-xs font-semibold text-amber-300">Inferred / uncertain</div>
            <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-amber-100/80">{blueprint.uncertainties.map((item, i) => <li key={i}>{item}</li>)}</ul>
          </div>}
          <div className="text-[10px] leading-relaxed text-ink-500">Preview uses the supplied voxel blueprint. It is not a Minecraft world screenshot. Confirm the blueprint before construction.</div>
        </aside>
      </div>
    </section>
  );
}
