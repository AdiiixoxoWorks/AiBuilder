import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Camera,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCopy,
  Cpu,
  Crosshair,
  Download,
  ExternalLink,
  FileText,
  Folder,
  History,
  ImagePlus,
  Info,
  KeyRound,
  Layers,
  LogOut,
  Mic,
  Package,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  ScrollText,
  Shield,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Volume2,
  VolumeX,
  Wand2,
  X,
} from 'lucide-react';
import { ApiError, downloadLogs, formatDateTime, formatTime, get, patch, post, put, relativeTime, screenshotUrl, uploadImages } from './api';
import { Badge, CopyButton, EmptyState, ErrorBanner, KV, Panel, RiskBadge, Spinner, StateBadge, StatusDot, Th, Td, Toggle, obsText } from './ui';

const STYLE_SUGGESTIONS = ['japanese', 'castle', 'cabin', 'modern', 'house', 'medieval', 'rustic', 'tower'];

// ------------------------------------------------------------------ New Build

export function NewBuildPage({ onCreated, onError, busy, setBusy }: any) {
  const [form, setForm] = useState<any>({
    name: '',
    description: '',
    mode: 'creative',
    footprint_w: 9,
    footprint_d: 9,
    height: 6,
    style: 'japanese',
    palette_pref: '',
    complexity: 'balanced',
    material_restrictions: '',
    protected_structures: "Do not touch existing structures, chests, farms or other players' property.",
    notes: '',
    construction_mode: 'exact',
    use_coordinates: false,
    corner_a_x: '', corner_a_y: '', corner_a_z: '',
    corner_b_x: '', corner_b_y: '', corner_b_z: '',
    front_direction: 'south',
  });
  const [files, setFiles] = useState<File[]>([]);
  const [previews, setPreviews] = useState<string[]>([]);
  const [localError, setLocalError] = useState('');
  const fileRef = useRef<HTMLInputElement | null>(null);
  const working = busy === 'new-build';

  useEffect(() => {
    const urls = files.map((f) => URL.createObjectURL(f));
    setPreviews(urls);
    return () => urls.forEach((u) => URL.revokeObjectURL(u));
  }, [files]);

  const set = (key: string, value: any) => setForm((f: any) => ({ ...f, [key]: value }));

  const addFiles = (list: FileList | null) => {
    if (!list) return;
    const incoming = Array.from(list);
    const allowed = ['image/png', 'image/jpeg', 'image/webp'];
    const bad = incoming.find((f) => !allowed.includes(f.type));
    if (bad) {
      setLocalError(`Unsupported file type: ${bad.name}. Use PNG, JPEG or WebP.`);
      return;
    }
    const tooBig = incoming.find((f) => f.size > 8 * 1024 * 1024);
    if (tooBig) {
      setLocalError(`${tooBig.name} is larger than 8 MB.`);
      return;
    }
    setLocalError('');
    setFiles((prev) => [...prev, ...incoming].slice(0, 6));
    if (fileRef.current) fileRef.current.value = '';
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLocalError('');
    if (form.name.trim().length < 3) {
      setLocalError('Give the project a name with at least 3 characters.');
      return;
    }
    if (form.description.trim().length < 10) {
      setLocalError('Describe what to build in at least 10 characters.');
      return;
    }
    let coordinateInstruction = '';
    let exactCorners: { corner_a: any; corner_b: any } | null = null;
    const useCoords = form.construction_mode === 'exact' && form.use_coordinates;
    if (useCoords) {
      const keys = ['corner_a_x', 'corner_a_y', 'corner_a_z', 'corner_b_x', 'corner_b_y', 'corner_b_z'];
      if (keys.some((key) => String(form[key]).trim() === '' || !Number.isInteger(Number(form[key])))) {
        setLocalError('Enter whole-number X, Y and Z values for both corners.');
        return;
      }
      const a = { x: Number(form.corner_a_x), y: Number(form.corner_a_y), z: Number(form.corner_a_z) };
      const b = { x: Number(form.corner_b_x), y: Number(form.corner_b_y), z: Number(form.corner_b_z) };
      const width = Math.abs(b.x - a.x) + 1;
      const depth = Math.abs(b.z - a.z) + 1;
      const height = Math.abs(b.y - a.y) + 1;
      if (width < 3 || depth < 3 || height < 3 || width > 41 || depth > 41 || height > 40) {
        setLocalError(`The selected area is ${width} × ${height} × ${depth} blocks. Width/depth must be 3–41 and height 3–40 blocks.`);
        return;
      }
      exactCorners = { corner_a: a, corner_b: b };
      coordinateInstruction = `\n\nEXACT MINECRAFT BUILD AREA (user supplied; do not reinterpret): First corner A (upper-left reference): X=${a.x}, Y=${a.y}, Z=${a.z}. Opposite corner B (lower-right reference): X=${b.x}, Y=${b.y}, Z=${b.z}. Inclusive bounds: X=${Math.min(a.x, b.x)}..${Math.max(a.x, b.x)}, Y=${Math.min(a.y, b.y)}..${Math.max(a.y, b.y)}, Z=${Math.min(a.z, b.z)}..${Math.max(a.z, b.z)}. Footprint=${width} blocks wide × ${depth} blocks deep; vertical span=${height} blocks. Front/entrance faces ${String(form.front_direction).toUpperCase()}. Place the front facade toward that direction. Keep every planned block inside these bounds. Do not move or expand the area. Treat Y as Minecraft vertical height.`;
    }
    setBusy?.('new-build');
    try {
      const payload = {
        name: form.name.trim(),
        description: `${form.description.trim()}${coordinateInstruction}`,
        mode: form.mode,
        style: form.style,
        palette_pref: form.palette_pref,
        complexity: form.complexity,
        material_restrictions: form.material_restrictions,
        protected_structures: form.protected_structures,
        notes: form.notes,
        footprint_w: useCoords ? Math.abs(Number(form.corner_b_x) - Number(form.corner_a_x)) + 1 : Math.min(41, Math.max(3, Math.floor(Number(form.footprint_w) || 9))),
        footprint_d: useCoords ? Math.abs(Number(form.corner_b_z) - Number(form.corner_a_z)) + 1 : Math.min(41, Math.max(3, Math.floor(Number(form.footprint_d) || 9))),
        height: useCoords ? Math.abs(Number(form.corner_b_y) - Number(form.corner_a_y)) + 1 : Math.min(40, Math.max(3, Math.floor(Number(form.height) || 6))),
      };
      const res = await post('/projects', payload, { timeoutMs: 30000 });
      const pid = res.project.id;
      let uploadError = '';
      if (files.length > 0) {
        try {
          await uploadImages(pid, files);
        } catch (err: any) {
          uploadError = err?.message || 'Reference image upload failed.';
        }
      }
      const blueprintBody: any = { construction_mode: form.construction_mode, orientation: form.front_direction };
      if (exactCorners) Object.assign(blueprintBody, exactCorners);
      await onCreated?.(pid, uploadError, blueprintBody);
    } catch (err: any) {
      setLocalError(err?.message || 'Could not create the project.');
      onError?.(err?.message || 'Could not create the project.');
    } finally {
      setBusy?.(null);
    }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="rounded-xl border border-ink-700/80 bg-gradient-to-br from-ink-850 via-ink-850 to-mcb-900/20 p-5">
        <div className="kicker mb-1">Design brief</div>
        <h2 className="font-display text-xl font-bold tracking-tight text-white">Describe the build. Review the plan. Then approve it.</h2>
        <p className="mt-1 max-w-3xl text-sm leading-relaxed text-ink-300">
          Creating a project and generating a plan never starts construction. The planner produces phases, estimated materials and guided steps. You review and approve the plan, press Start, and confirm the worksite before any game input.
        </p>
      </div>

      <form onSubmit={submit} className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-4">
          <Panel kicker="Identity" title="Project" icon={<Folder size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
            <div>
              <label htmlFor="nb-name" className="label mb-1.5 block">Project name</label>
              <input id="nb-name" className="input" placeholder="Japanese Samurai House" value={form.name} onChange={(e) => set('name', e.target.value)} maxLength={80} required />
            </div>
            <div>
              <label htmlFor="nb-desc" className="label mb-1.5 block">Natural-language description</label>
              <textarea
                id="nb-desc"
                className="textarea min-h-[130px]"
                placeholder="Build a Japanese samurai house with a black and red layered roof, dark oak framing, a stone foundation, lanterns, a garden, and a storage room. Follow the uploaded reference images as closely as practical. Do not touch existing structures."
                value={form.description}
                onChange={(e) => set('description', e.target.value)}
                maxLength={6000}
                required
              />
              <div className="mt-1 flex justify-between text-[10px] text-ink-500"><span>Style, palette, rooms, features and restrictions all help the planner.</span><span className="font-mono">{form.description.length} / 6000</span></div>
            </div>
            <div>
              <div className="label mb-1.5">Game mode</div>
              <div className="grid gap-2 sm:grid-cols-2">
                {[
                  { id: 'creative', title: 'Creative', text: 'No material gathering. Guided placement, flight and inventory selection through visible GUI controls.' },
                  { id: 'survival', title: 'Survival', text: 'Bill of materials, gathering checklist, readiness confirmation, then guided placement. No cheats or flight.' },
                ].map((m) => (
                  <button type="button" key={m.id} onClick={() => set('mode', m.id)} className={`rounded-xl border p-3 text-left transition ${form.mode === m.id ? 'border-mcb-500/70 bg-mcb-500/10 shadow-glow' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
                    <div className="flex items-center justify-between"><span className="font-display text-sm font-semibold text-white">{m.title}</span>{form.mode === m.id && <Check size={15} className="text-mcb-400" />}</div>
                    <div className="mt-1 text-[11px] leading-relaxed text-ink-300">{m.text}</div>
                  </button>
                ))}
              </div>
            </div>
          </Panel>

          <Panel kicker="Build site" title="Construction mode, world coordinates & front" icon={<Crosshair size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
            <div className="grid gap-2 sm:grid-cols-2">
              <button type="button" onClick={() => set('construction_mode', 'exact')} className={`rounded-xl border p-3 text-left transition ${form.construction_mode === 'exact' ? 'border-mcb-500/70 bg-mcb-500/10 shadow-glow' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
                <div className="flex items-center justify-between"><span className="font-display text-sm font-semibold text-white">Exact-Coordinate Mode</span>{form.construction_mode === 'exact' && <Check size={15} className="text-mcb-400" />}</div>
                <div className="mt-1 text-[11px] leading-relaxed text-ink-300">Build inside known bounds or dimensions. Blocks never leave the approved footprint and height. You can enter exact corners below or use the generated dimensions.</div>
              </button>
              <button type="button" onClick={() => set('construction_mode', 'terrain')} className={`rounded-xl border p-3 text-left transition ${form.construction_mode === 'terrain' ? 'border-mcb-500/70 bg-mcb-500/10 shadow-glow' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
                <div className="flex items-center justify-between"><span className="font-display text-sm font-semibold text-white">Terrain-Adaptive Mode</span>{form.construction_mode === 'terrain' && <Check size={15} className="text-mcb-400" />}</div>
                <div className="mt-1 text-[11px] leading-relaxed text-ink-300">After the project is created, capture the build location, survey the ground, protect trees or structures, then fit a stepped foundation to the observed slope.</div>
              </button>
            </div>
            <div>
              <label htmlFor="nb-front-always" className="label mb-1.5 block">Front / entrance faces</label>
              <select id="nb-front-always" className="select" value={form.front_direction} onChange={(e) => set('front_direction', e.target.value)}><option value="north">North (-Z)</option><option value="south">South (+Z)</option><option value="east">East (+X)</option><option value="west">West (-X)</option></select>
              <div className="mt-1 text-[10px] text-ink-500">The front facade, door and entrance face this direction in Minecraft.</div>
            </div>
            {form.construction_mode === 'exact' && <label className="flex items-start gap-2 rounded-lg border border-ink-700 bg-ink-900/50 p-3 text-xs">
              <input type="checkbox" checked={form.use_coordinates} onChange={(e) => set('use_coordinates', e.target.checked)} className="mt-0.5" />
              <span><strong className="block text-white">Build inside exact coordinates</strong><span className="text-ink-400">Enter two opposite Minecraft corners. The blueprint will be placed inside these inclusive bounds with the selected front direction.</span></span>
            </label>}
            {form.construction_mode === 'exact' && form.use_coordinates && <>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-lg border border-ink-700 p-3">
                  <div className="mb-2 text-xs font-semibold text-white">First corner — A (upper-left reference)</div>
                  <div className="grid grid-cols-3 gap-2">{(['x','y','z'] as const).map((axis) => <div key={axis}><label className="label mb-1 block" htmlFor={`nb-a-${axis}`}>{axis.toUpperCase()}</label><input id={`nb-a-${axis}`} type="number" step="1" className="input px-2" placeholder={axis.toUpperCase()} value={form[`corner_a_${axis}`]} onChange={(e) => set(`corner_a_${axis}`, e.target.value)} required /></div>)}</div>
                </div>
                <div className="rounded-lg border border-ink-700 p-3">
                  <div className="mb-2 text-xs font-semibold text-white">Last corner — B (opposite / lower-right reference)</div>
                  <div className="grid grid-cols-3 gap-2">{(['x','y','z'] as const).map((axis) => <div key={axis}><label className="label mb-1 block" htmlFor={`nb-b-${axis}`}>{axis.toUpperCase()}</label><input id={`nb-b-${axis}`} type="number" step="1" className="input px-2" placeholder={axis.toUpperCase()} value={form[`corner_b_${axis}`]} onChange={(e) => set(`corner_b_${axis}`, e.target.value)} required /></div>)}</div>
                </div>
              </div>
              <div className="rounded-lg bg-ink-900/60 p-3 text-[11px] leading-relaxed text-ink-300">All coordinates are Minecraft block coordinates. Both corners are inclusive; the app calculates the bounding dimensions from their differences and swaps width/depth for east/west fronts. The builder must stay inside this area. Negative coordinates are allowed.</div>
            </>}
            {form.construction_mode === 'terrain' && <div className="rounded-lg border border-sky-700/40 bg-sky-950/20 p-3 text-[11px] leading-relaxed text-sky-100">Terrain-Adaptive Mode needs a survey before a blueprint can be generated. The project is created first, then you capture the build location, record terrain observations from guided inspection, evaluate footprints and generate the adapted foundation.</div>}
          </Panel>

          <Panel kicker="Geometry & style" title="Build parameters" icon={<Layers size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="nb-w" className="label mb-1.5 block">Footprint width (3–41)</label>
                <input id="nb-w" type="number" min={3} max={41} className="input" value={form.footprint_w} onChange={(e) => set('footprint_w', e.target.value)} />
              </div>
              <div>
                <label htmlFor="nb-d" className="label mb-1.5 block">Footprint depth (3–41)</label>
                <input id="nb-d" type="number" min={3} max={41} className="input" value={form.footprint_d} onChange={(e) => set('footprint_d', e.target.value)} />
              </div>
              <div>
                <label htmlFor="nb-h" className="label mb-1.5 block">Approx. height (3–40)</label>
                <input id="nb-h" type="number" min={3} max={40} className="input" value={form.height} onChange={(e) => set('height', e.target.value)} />
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="nb-style" className="label mb-1.5 block">Preferred style</label>
                <input id="nb-style" className="input" list="style-list" placeholder="japanese, castle, cabin, modern…" value={form.style} onChange={(e) => set('style', e.target.value)} maxLength={120} />
                <datalist id="style-list">{STYLE_SUGGESTIONS.map((s) => <option key={s} value={s} />)}</datalist>
              </div>
              <div>
                <label htmlFor="nb-complexity" className="label mb-1.5 block">Complexity preference</label>
                <select id="nb-complexity" className="select" value={form.complexity} onChange={(e) => set('complexity', e.target.value)}>
                  <option value="simple">Simple — fewer details, fewer blocks</option>
                  <option value="balanced">Balanced</option>
                  <option value="detailed">Detailed — more trim, windows and accents</option>
                </select>
              </div>
            </div>
            <div>
              <label htmlFor="nb-palette" className="label mb-1.5 block">Preferred block palette (optional)</label>
              <input id="nb-palette" className="input" placeholder="e.g. stone bricks, dark oak planks, dark oak stairs, red concrete, lanterns" value={form.palette_pref} onChange={(e) => set('palette_pref', e.target.value)} maxLength={400} />
              <div className="mt-1 text-[10px] text-ink-500">Up to 9 palette types are used. Unknown names fall back to the style palette.</div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="nb-restrict" className="label mb-1.5 block">Material restrictions (optional)</label>
                <textarea id="nb-restrict" className="textarea min-h-[70px] text-xs" placeholder="e.g. no nether materials, avoid rare ores" value={form.material_restrictions} onChange={(e) => set('material_restrictions', e.target.value)} maxLength={1000} />
              </div>
              <div>
                <label htmlFor="nb-protect" className="label mb-1.5 block">Protected structures</label>
                <textarea id="nb-protect" className="textarea min-h-[70px] text-xs" placeholder="What must never be touched?" value={form.protected_structures} onChange={(e) => set('protected_structures', e.target.value)} maxLength={1000} />
              </div>
            </div>
            <div>
              <label htmlFor="nb-notes" className="label mb-1.5 block">Optional notes</label>
              <textarea id="nb-notes" className="textarea min-h-[60px] text-xs" placeholder="Anything else the planner should know" value={form.notes} onChange={(e) => set('notes', e.target.value)} maxLength={2000} />
            </div>
          </Panel>
        </div>

        <div className="space-y-4">
          <Panel kicker="References" title={`Reference images (${files.length}/6)`} icon={<ImagePlus size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
            <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" multiple className="hidden" onChange={(e) => addFiles(e.target.files)} />
            <button type="button" className="btn w-full" onClick={() => fileRef.current?.click()} disabled={working}><Upload size={14} /> Add reference images</button>
            <div className="text-[11px] leading-relaxed text-ink-400">PNG, JPEG or WebP, up to 8 MB each. Images are analyzed locally for colors and composition. They are sent to a vision model only if you enable an external vision provider and external image sharing.</div>
            {previews.length > 0 && (
              <div className="grid grid-cols-2 gap-2">
                {files.map((f, i) => (
                  <div key={`${f.name}-${i}`} className="group relative overflow-hidden rounded-lg border border-ink-700 bg-ink-900">
                    <img src={previews[i]} alt={f.name} className="aspect-[4/3] w-full object-cover" />
                    <div className="truncate px-2 py-1 text-[10px] text-ink-200">{f.name}</div>
                    <button type="button" className="absolute right-1 top-1 rounded bg-black/70 p-1 text-ink-200 hover:text-mcb-300" onClick={() => setFiles((prev) => prev.filter((_, idx) => idx !== i))} aria-label={`Remove ${f.name}`}><X size={12} /></button>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <Panel kicker="Safety" title="What happens next" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="space-y-2 p-4 text-[11px] leading-relaxed text-ink-300">
            <div className="flex gap-2"><span className="font-mono text-mcb-400">01</span><span>Project is saved locally. Uploaded images stay in the local app data folder.</span></div>
            <div className="flex gap-2"><span className="font-mono text-mcb-400">02</span><span>A structured plan is generated: interpretation, dimensions, palette, phases, estimated materials and guided steps.</span></div>
            <div className="flex gap-2"><span className="font-mono text-mcb-400">03</span><span>You review, revise or edit the plan and approve it. Nothing runs yet.</span></div>
            <div className="flex gap-2"><span className="font-mono text-mcb-400">04</span><span>Start asks for Minecraft focus and worksite confirmation. Each placement, removal or mining action asks for its own approval.</span></div>
          </Panel>

          {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
          <button type="submit" className="btn btn-primary w-full py-3" disabled={working}>
            {working ? <Spinner /> : <Wand2 size={16} />} {working ? 'Creating project & generating plan…' : 'Create project & generate plan'}
          </button>
          <div className="text-center text-[10px] text-ink-500">This does not start construction or send any Minecraft input.</div>
        </div>
      </form>
    </div>
  );
}

// ------------------------------------------------------------------ Projects

export function ProjectsPage({ projects, activeProjectId, onOpen, onDelete, onNew, onOpenPlanFor, onOpenBlueprint }: any) {
  const [deleting, setDeleting] = useState<string | null>(null);
  const [error, setError] = useState('');
  const remove = async (p: any) => {
    if (!window.confirm(`Delete project “${p.name}”? This removes its plans, images, screenshots, checkpoints and logs from this computer. This cannot be undone.`)) return;
    setDeleting(p.id);
    setError('');
    try {
      await onDelete?.(p);
    } catch (err: any) {
      setError(err?.message || 'Could not delete project.');
    } finally {
      setDeleting(null);
    }
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><div className="kicker">Persistent builds</div><h2 className="font-display text-xl font-bold text-white">Projects</h2><p className="text-xs text-ink-300">Every project keeps its brief, references, plans, jobs, checkpoints and logs in local SQLite storage.</p></div>
        <button className="btn btn-primary" onClick={onNew}><Plus size={15} /> New Build</button>
      </div>
      {error && <ErrorBanner message={error} onDismiss={() => setError('')} />}
      {projects.length === 0 ? (
        <EmptyState icon={<Folder size={32} />} title="No projects yet" text="Create a build brief with a description, optional reference images and a game mode." action={<button className="btn btn-primary" onClick={onNew}><Plus size={15} /> Create your first build</button>} />
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {projects.map((p: any) => {
            const pct = p.steps_total ? Math.round((p.steps_completed / p.steps_total) * 100) : 0;
            return (
              <article key={p.id} className={`panel flex flex-col p-4 ${p.id === activeProjectId ? 'border-mcb-500/40' : ''}`}>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5"><Badge tone={p.mode === 'creative' ? 'cyan' : 'amber'}>{p.mode}</Badge>{p.id === activeProjectId && <Badge tone="red">Active</Badge>}</div>
                    <h3 className="mt-1.5 truncate font-display text-base font-semibold text-white" title={p.name}>{p.name}</h3>
                  </div>
                  <button className="btn btn-ghost btn-sm p-1.5 text-ink-400 hover:text-mcb-300" onClick={() => remove(p)} disabled={deleting === p.id} title="Delete project" aria-label={`Delete ${p.name}`}>{deleting === p.id ? <Spinner size={13} /> : <Trash2 size={14} />}</button>
                </div>
                <p className="mt-1 line-clamp-2 min-h-[32px] text-xs leading-relaxed text-ink-300">{p.description || 'No description'}</p>
                <div className="mt-3 grid grid-cols-2 gap-2 text-[11px]">
                  <div className="rounded-lg border border-ink-700 bg-ink-900/50 px-2.5 py-1.5"><div className="label">Plan</div><div className="mt-0.5 text-ink-100">{p.plan_title ? `${p.plan_title} v${p.plan_version}` : 'None'}</div></div>
                  <div className="rounded-lg border border-ink-700 bg-ink-900/50 px-2.5 py-1.5"><div className="label">Plan status</div><div className="mt-0.5"><Badge tone={p.plan_status === 'approved' ? 'green' : p.plan_status === 'completed' ? 'cyan' : p.plan_status ? 'amber' : 'muted'}>{p.plan_status || 'no plan'}</Badge></div></div>
                </div>
                <div className="mt-3">
                  <div className="flex justify-between text-[10px] text-ink-400"><span>{p.steps_completed} / {p.steps_total} steps completed</span><span className="font-mono">{pct}%</span></div>
                  <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink-700"><div className="h-full rounded-full bg-gradient-to-r from-mcb-600 to-mcb-400" style={{ width: `${pct}%` }} /></div>
                </div>
                <div className="mt-2 flex items-center justify-between text-[10px] text-ink-500"><span>Updated {relativeTime(p.updated_at)}</span>{p.latest_job && <span>Last job: {p.latest_job.status}</span>}</div>
                <div className="mt-3 flex flex-wrap gap-1.5 border-t border-ink-700/60 pt-3">
                  <button className="btn btn-sm btn-primary" onClick={() => onOpen(p.id)}><Play size={12} /> Open</button>
                  {p.plan_id && <button className="btn btn-sm" onClick={() => onOpenPlanFor(p.id)}><FileText size={12} /> Review plan</button>}
                  {(p.plan_id || p.blueprint_version) && <button className="btn btn-sm" onClick={() => onOpenBlueprint?.(p.id)}><Layers size={12} /> Blueprint</button>}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}

// --------------------------------------------------------------- Saved Plans

export function PlansPage({ projects, onOpenPlanFor, onOpenProject, onOpenBlueprint }: any) {
  const withPlans = projects.filter((p: any) => p.plan_id);
  return (
    <div className="space-y-4">
      <div><div className="kicker">Review & approvals</div><h2 className="font-display text-xl font-bold text-white">Saved Plans</h2><p className="text-xs text-ink-300">Each project keeps its current plan version. Older versions stay in the local database; revisions and edits always reset approval to draft.</p></div>
      {withPlans.length === 0 ? (
        <EmptyState icon={<FileText size={32} />} title="No saved plans yet" text="Create a project and generate a plan. Plans are saved automatically and never start construction by themselves." />
      ) : (
        <div className="space-y-2.5">
          {withPlans.map((p: any) => (
            <div key={p.id} className="panel flex flex-wrap items-center gap-3 p-4">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-ink-700 bg-ink-900"><FileText size={18} className="text-mcb-400" /></div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <h3 className="truncate font-display text-sm font-semibold text-white">{p.plan_title || p.name}</h3>
                  <Badge tone="muted">v{p.plan_version}</Badge>
                  <Badge tone={p.plan_status === 'approved' ? 'green' : p.plan_status === 'completed' ? 'cyan' : 'amber'}>{p.plan_status}</Badge>
                  <Badge tone={p.mode === 'creative' ? 'cyan' : 'amber'}>{p.mode}</Badge>
                  {p.mode === 'survival' && <Badge tone={p.materials_ready ? 'green' : 'amber'}>{p.materials_ready ? 'materials ready' : 'materials not ready'}</Badge>}
                </div>
                <div className="mt-1 text-xs text-ink-300">{p.name} · {p.footprint_w}×{p.footprint_d}×{p.height} · {p.steps_completed}/{p.steps_total} steps completed · updated {relativeTime(p.updated_at)}</div>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button className="btn btn-sm btn-primary" onClick={() => onOpenPlanFor(p.id)}><Pencil size={12} /> Review / Edit</button>
                <button className="btn btn-sm" onClick={() => onOpenBlueprint?.(p.id)}><Layers size={12} /> Blueprint & Terrain</button>
                <button className="btn btn-sm" onClick={() => onOpenProject(p.id)}>Open project</button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Jobs

export function JobsPage({ jobs, projects, controller, detail, onOpenProject, onOpenRecoveryJob, onOpenRecovery }: any) {
  const projectName = (id: string) => projects.find((p: any) => p.id === id)?.name || id;
  const active = jobs.filter((j: any) => ['running', 'waiting_approval', 'paused', 'queued'].includes(j.status));
  const recent = jobs.filter((j: any) => !active.includes(j)).slice(0, 15);
  return (
    <div className="space-y-4">
      <div><div className="kicker">Queue & checkpoints</div><h2 className="font-display text-xl font-bold text-white">Active Jobs</h2><p className="text-xs text-ink-300">Only one job can run at a time. Paused and interrupted jobs never resume automatically.</p></div>
      <div className="grid gap-3 md:grid-cols-3">
        <div className="panel p-3.5"><div className="label">Controller state</div><div className="mt-1.5"><StateBadge state={controller?.state || 'idle'} /></div><div className="mt-1 text-[11px] text-ink-300">Owner: {controller?.owner === 'ai' ? 'AI' : 'User'} · {controller?.ws_clients ?? 0} live browser(s)</div></div>
        <div className="panel p-3.5"><div className="label">Current job</div><div className="mt-1 truncate font-mono text-sm text-white">{controller?.job_id || 'None'}</div><div className="mt-1 truncate text-[11px] text-ink-300">{controller?.step_title || controller?.current_task || 'No step in progress'}</div></div>
        <div className="panel p-3.5"><div className="label">Verified actions</div><div className="mt-1 font-mono text-sm text-white">{controller?.verified_actions ?? 0} / {controller?.total_actions_planned ?? 0}</div><div className="mt-1 truncate text-[11px] text-ink-300">{controller?.last_verified_action || 'None yet'}</div></div>
      </div>

      {detail?.recovery && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-amber-50">
          <div><div className="font-semibold">Recovery available for {detail.project?.name}</div><div className="text-xs opacity-80">Job {detail.recovery.job.id} is {detail.recovery.job.status}. Review a fresh screenshot and confirm before recovering.</div></div>
          <button className="btn btn-sm border-warn/50 bg-warn/20 text-amber-50" onClick={() => onOpenRecovery(detail.recovery)}><RotateCcw size={13} /> Review recovery</button>
        </div>
      )}

      <Panel kicker="Live queue" title={`Active & paused jobs (${active.length})`} icon={<Play size={15} className="text-mcb-400" />} bodyClass="p-3">
        {active.length === 0 ? (
          <div className="py-4 text-center text-xs text-ink-400">No active or paused jobs. Start an approved plan from the Dashboard control rail.</div>
        ) : (
          <div className="space-y-2">
            {active.map((j: any) => (
              <div key={j.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-ink-700 bg-ink-900/50 px-3 py-2.5">
                <StateBadge state={j.status} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-white">{projectName(j.project_id)} <span className="font-mono text-[10px] text-ink-500">{j.id}</span></div>
                  <div className="truncate text-[11px] text-ink-300">{j.current_task || j.pause_reason || '—'} · {j.verified_actions || 0} verified · updated {relativeTime(j.updated_at)}</div>
                </div>
                <button className="btn btn-sm" onClick={() => onOpenProject(j.project_id)}>Open project</button>
                {['paused', 'interrupted'].includes(j.status) && <button className="btn btn-sm border-warn/50 text-warn" onClick={() => onOpenRecoveryJob(j.id)}><RotateCcw size={12} /> Recovery…</button>}
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel kicker="Recent" title="Recent jobs" icon={<History size={15} className="text-mcb-400" />} bodyClass="p-3">
        {recent.length === 0 ? <div className="py-3 text-center text-xs text-ink-400">No finished jobs yet.</div> : (
          <div className="space-y-1.5">
            {recent.map((j: any) => (
              <div key={j.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-ink-800 bg-ink-900/30 px-3 py-2 text-xs">
                <StateBadge state={j.status} />
                <span className="min-w-0 flex-1 truncate text-ink-100">{projectName(j.project_id)} <span className="font-mono text-[10px] text-ink-500">{j.id}</span></span>
                <span className="font-mono text-[10px] text-ink-400">{j.verified_actions || 0} verified · {formatDateTime(j.updated_at)}</span>
                <button className="btn btn-sm btn-ghost" onClick={() => onOpenProject(j.project_id)}>Open</button>
              </div>
            ))}
          </div>
        )}
      </Panel>

      {detail?.checkpoints?.length > 0 && (
        <Panel kicker="Checkpoints" title={`Checkpoints for ${detail.project?.name}`} icon={<Save size={15} className="text-mcb-400" />} bodyClass="p-3">
          <div className="space-y-1.5">
            {detail.checkpoints.map((cp: any) => (
              <div key={cp.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-ink-800 bg-ink-900/30 px-3 py-2 text-xs">
                <Badge tone="muted">v{cp.version || 1}</Badge>
                <span className="min-w-0 flex-1 truncate text-ink-100">{cp.last_verified_action || 'No verified action yet'}</span>
                <span className="font-mono text-[10px] text-ink-400">{cp.completed_step_ids?.length || 0} done · {formatDateTime(cp.timestamp)}</span>
              </div>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ History

export function HistoryPage({ jobs, projects, detail, onOpenProject }: any) {
  const projectName = (id: string) => projects.find((p: any) => p.id === id)?.name || id;
  const finished = jobs.filter((j: any) => ['completed', 'stopped', 'interrupted', 'failed', 'paused'].includes(j.status));
  const completed = finished.filter((j: any) => j.status === 'completed').length;
  return (
    <div className="space-y-4">
      <div><div className="kicker">Completed & stopped runs</div><h2 className="font-display text-xl font-bold text-white">Build History</h2><p className="text-xs text-ink-300">A job is only marked completed when every planned step is verified. Stopped, paused and interrupted jobs keep their last verified checkpoint.</p></div>
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="panel p-3.5"><div className="label">Projects</div><div className="mt-1 font-display text-2xl font-bold text-white">{projects.length}</div></div>
        <div className="panel p-3.5"><div className="label">Finished jobs</div><div className="mt-1 font-display text-2xl font-bold text-white">{finished.length}</div></div>
        <div className="panel p-3.5"><div className="label">Completed jobs</div><div className="mt-1 font-display text-2xl font-bold text-signal">{completed}</div></div>
      </div>
      {finished.length === 0 ? (
        <EmptyState icon={<History size={32} />} title="No build history yet" text="Finished, stopped and interrupted jobs appear here with their verified action counts and checkpoints." />
      ) : (
        <div className="space-y-2">
          {finished.map((j: any) => (
            <div key={j.id} className="panel flex flex-wrap items-center gap-3 p-3.5">
              <StateBadge state={j.status} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-white">{projectName(j.project_id)} <span className="font-mono text-[10px] text-ink-500">{j.id}</span></div>
                <div className="truncate text-[11px] text-ink-300">{j.pause_reason || j.last_verified_action || '—'} · {j.verified_actions || 0} verified actions · {formatDateTime(j.updated_at)}</div>
              </div>
              <button className="btn btn-sm" onClick={() => onOpenProject(j.project_id)}>Open project</button>
            </div>
          ))}
        </div>
      )}
      {detail?.checkpoints?.length > 0 && (
        <Panel kicker="Checkpoint log" title={`${detail.project?.name} checkpoints`} icon={<Save size={15} className="text-mcb-400" />} bodyClass="p-3">
          <div className="space-y-1.5">
            {detail.checkpoints.map((cp: any) => (
              <div key={cp.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-ink-800 bg-ink-900/30 px-3 py-2 text-xs">
                <span className="min-w-0 flex-1 truncate text-ink-100">{cp.last_verified_action || 'Checkpoint'}</span>
                <span className="font-mono text-[10px] text-ink-400">{cp.completed_step_ids?.length || 0} completed · {formatDateTime(cp.timestamp)}</span>
              </div>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Providers

const PROVIDER_FORMS: Record<string, any> = {
  mock: { model: 'mock-builder-rules-v1', base_url: '', supports_vision: false },
  freebuff: { model: 'deepseek/deepseek-v4-flash-fast', base_url: 'https://api.freebuff.page/v1', supports_vision: false },
  nvidia: { model: 'nvidia/nemotron-3.5-super-vl-120b-a12b', base_url: 'https://integrate.api.nvidia.com/v1', supports_vision: true },
  ollama: { model: 'qwen2.5vl:7b', base_url: 'http://127.0.0.1:11434', supports_vision: true },
  openai_compatible: { model: '', base_url: 'https://api.openai.com/v1', supports_vision: false },
};

export function ProvidersPage({ provider, onRefreshAll, onError, onToast, setBusy, busy }: any) {
  const active = provider?.active_provider || 'mock';
  const [selected, setSelected] = useState<string>(active);
  const [form, setForm] = useState<any>({});
  const [apiKey, setApiKey] = useState('');
  const [allowExternal, setAllowExternal] = useState(false);
  const [temperature, setTemperature] = useState(0.3);
  const [timeoutSeconds, setTimeoutSeconds] = useState(45);
  const [localError, setLocalError] = useState('');
  const [testResult, setTestResult] = useState<any | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    if (!provider) return;
    setSelected(provider.active_provider || 'mock');
    setAllowExternal(!!provider.allow_external_images);
    setTemperature(Number(provider.temperature ?? 0.3));
    setTimeoutSeconds(Number(provider.timeout_seconds ?? 45));
    setTestResult(provider.status || null);
  }, [provider?.active_provider, provider?.freebuff_model, provider?.nvidia_model, provider?.ollama_model, provider?.openai_model, provider?.allow_external_images]);

  useEffect(() => {
    if (!provider) return;
    const defaults = PROVIDER_FORMS[selected] || PROVIDER_FORMS.mock;
    let model = defaults.model;
    let baseUrl = defaults.base_url;
    let vision = defaults.supports_vision;
    if (selected === 'freebuff') model = provider.freebuff_model || defaults.model;
    if (selected === 'nvidia') { model = provider.nvidia_model || defaults.model; baseUrl = provider.nvidia_base_url || defaults.base_url; vision = provider.nvidia_supports_vision ?? true; }
    if (selected === 'ollama') { model = provider.ollama_model || defaults.model; baseUrl = provider.ollama_base_url || defaults.base_url; vision = provider.ollama_supports_vision ?? true; }
    if (selected === 'openai_compatible') { model = provider.openai_model || ''; baseUrl = provider.openai_base_url || defaults.base_url; vision = provider.openai_supports_vision ?? false; }
    setForm({ model, base_url: baseUrl, supports_vision: vision });
    setApiKey('');
    setLocalError('');
  }, [selected, provider?.active_provider, provider?.freebuff_model, provider?.nvidia_model, provider?.ollama_model, provider?.openai_model, provider?.ollama_base_url, provider?.openai_base_url, provider?.ollama_supports_vision, provider?.openai_supports_vision, provider?.nvidia_supports_vision]);

  const catalog: any[] = provider?.catalog || [];
  const selectedInfo = catalog.find((c) => c.id === selected);
  const keyStatus = provider?.keys?.[selected];
  const keyConfigured = keyStatus && Object.values(keyStatus).some(Boolean);
  const isExternal = !!selectedInfo?.external;

  const save = async () => {
    setLocalError('');
    setSaving(true);
    try {
      const payload: any = { active_provider: selected, temperature, timeout_seconds: timeoutSeconds };
      if (selected === 'freebuff') payload.freebuff_model = form.model;
      if (selected === 'nvidia') {
        payload.nvidia_model = form.model;
        payload.nvidia_supports_vision = !!form.supports_vision;
      }
      if (selected === 'ollama') {
        payload.ollama_model = form.model;
        payload.ollama_base_url = form.base_url;
        payload.ollama_supports_vision = !!form.supports_vision;
      }
      if (selected === 'openai_compatible') {
        payload.openai_model = form.model;
        payload.openai_base_url = form.base_url;
        payload.openai_supports_vision = !!form.supports_vision;
      }
      if (isExternal) payload.allow_external_images = !!allowExternal;
      await patch('/providers', payload);
      if (apiKey.trim() && (selected === 'freebuff' || selected === 'nvidia' || selected === 'openai_compatible')) {
        await patch('/providers', { api_key: apiKey.trim() });
      }
      setApiKey('');
      onToast?.(`Provider saved. Active provider: ${selectedInfo?.label || selected}.`);
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Could not save provider settings.');
    } finally {
      setSaving(false);
    }
  };

  const test = async () => {
    setLocalError('');
    setTesting(true);
    try {
      const res = await post('/providers/test', { provider_id: selected }, { timeoutMs: 0 });
      setTestResult(res);
      onToast?.(res.ok ? `Provider test OK: ${res.label || selected}` : `Provider test failed: ${res.detail || 'see details'}`);
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Provider test failed.');
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="space-y-4">
      <div><div className="kicker">Bring your own model</div><h2 className="font-display text-xl font-bold text-white">AI Providers</h2><p className="text-xs leading-relaxed text-ink-300">The active provider and model are always shown in the top bar and dashboard. The app never silently switches to a paid model. The deterministic safety controller and Stop button do not depend on any provider.</p></div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {catalog.map((c: any) => (
          <button key={c.id} type="button" onClick={() => setSelected(c.id)} className={`rounded-xl border p-3.5 text-left transition ${selected === c.id ? 'border-mcb-500/70 bg-mcb-500/[0.07] shadow-glow' : 'border-ink-700 bg-ink-850/80 hover:border-ink-500'}`}>
            <div className="flex items-start justify-between gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-ink-700 bg-ink-900">{c.id === 'mock' ? <Bot size={16} className="text-signal" /> : c.id === 'ollama' ? <Cpu size={16} className="text-signal" /> : <Sparkles size={16} className="text-mcb-400" />}</div>
              <div className="flex flex-col items-end gap-1">{active === c.id && <Badge tone="green">Active</Badge>}{selected === c.id && <Badge tone="red">Selected</Badge>}</div>
            </div>
            <div className="mt-2 font-display text-sm font-semibold text-white">{c.label}</div>
            <div className="mt-1"><Badge tone={c.external ? 'amber' : 'green'}>{c.tag}</Badge></div>
            <div className="mt-2 text-[11px] leading-relaxed text-ink-300">{c.summary}</div>
            <div className="mt-2 flex flex-wrap gap-1"><Badge tone={c.external ? 'amber' : 'green'}>{c.external ? 'External network' : 'Local'}</Badge><Badge tone={c.vision ? 'cyan' : 'muted'}>{c.vision ? 'Vision capable' : 'Text only'}</Badge></div>
          </button>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Panel kicker="Configuration" title={selectedInfo?.label || selected} icon={<KeyRound size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
          {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
          {selected === 'mock' && (
            <div className="rounded-lg border border-signal/25 bg-signal/5 p-3 text-xs leading-relaxed text-ink-200">
              Mock mode uses deterministic local rules. It needs no network, no key and no model. Chat replies, plan revisions and suggestions come from local rules. It does not analyze images or screenshots; inventory counts stay Unknown. Use it for development, demos and tests.
            </div>
          )}
          {selected === 'freebuff' && (
            <div className="space-y-3">
              <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-3 text-[11px] leading-relaxed text-ink-300">
                Official Freebuff API: <code className="rounded bg-ink-800 px-1 text-ink-100">https://api.freebuff.page/v1</code> (OpenAI-compatible, verified 2026-12-17). The official docs document text chat, models and health only. <span className="text-warn">Image input is not documented, so this app never sends images to Freebuff.</span> Your desktop Freebuff model pool is not used. Usage follows your own API key's allowance and limits. Get a key at{' '}
                <a className="inline-flex items-center gap-0.5 text-mcb-300 underline hover:text-mcb-200" href="https://freebuff.com/account/api" target="_blank" rel="noreferrer noopener">freebuff.com/account/api <ExternalLink size={10} /></a>.
              </div>
              <div>
                <label htmlFor="pf-fb-model" className="label mb-1.5 block">Freebuff model</label>
                <select id="pf-fb-model" className="select" value={form.model || ''} onChange={(e) => setForm((f: any) => ({ ...f, model: e.target.value }))}>
                  {(provider?.freebuff_models || []).map((m: string) => <option key={m} value={m}>{m}</option>)}
                </select>
                <div className="mt-1 text-[10px] text-ink-500">Model list from the official docs checked 2026-12-17. Availability and limits depend on your Freebuff API key.</div>
              </div>
              <div>
                <label htmlFor="pf-fb-key" className="label mb-1.5 block">Freebuff API key</label>
                <input id="pf-fb-key" type="password" className="input font-mono text-xs" autoComplete="off" spellCheck={false} placeholder={keyConfigured ? 'Key stored securely — enter a new key to replace it' : 'Paste fb-free API key (stored in Keychain or FEEBUFF env)'} value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
                <div className="mt-1 text-[10px] text-ink-500">Keys are stored in the OS keychain when available, or read from the FEEBUFF_API_KEY environment variable. Keys are never returned to the browser, logged or saved in SQLite.</div>
              </div>
            </div>
          )}
          {selected === 'nvidia' && (
            <div className="space-y-3">
              <div className="rounded-lg border border-warn/30 bg-warn/5 p-3 text-[11px] leading-relaxed text-amber-100">
                NVIDIA NIM hosted API: <code className="rounded bg-ink-800 px-1 text-ink-100">https://integrate.api.nvidia.com/v1</code> (OpenAI-compatible). <span className="font-semibold">This is a cloud service, not offline: it needs internet.</span> The free trial tier needs no credit card and has rate limits; NVIDIA's trial terms apply. Text prompts and project context leave this Mac. Images are sent only if the model supports vision and you enable external image sharing below. Get a free key at{' '}
                <a className="inline-flex items-center gap-0.5 text-mcb-300 underline hover:text-mcb-200" href="https://build.nvidia.com/settings" target="_blank" rel="noreferrer noopener">build.nvidia.com/settings <ExternalLink size={10} /></a>.
                For offline use, choose <span className="font-semibold">Ollama (local)</span> instead.
              </div>
              <div>
                <label htmlFor="pf-nv-model" className="label mb-1.5 block">NVIDIA model</label>
                <select id="pf-nv-model" className="select font-mono text-xs" value={form.model || ''} onChange={(e) => setForm((f: any) => ({ ...f, model: e.target.value }))}>
                  {(provider?.nvidia_models || []).map((m: string) => <option key={m} value={m}>{m}</option>)}
                </select>
                <div className="mt-1 text-[10px] text-ink-500">Model list from integrate.api.nvidia.com/v1/models checked 2026-12-17. Free endpoints and availability can change on build.nvidia.com.</div>
              </div>
              <Toggle checked={!!form.supports_vision} onChange={(v) => setForm((f: any) => ({ ...f, supports_vision: v }))} label="Model supports image input" description="Enable only for vision-capable models such as nvidia/nemotron-3.5-super-vl-120b-a12b. External image sharing must also be enabled below." />
              <div>
                <label htmlFor="pf-nv-key" className="label mb-1.5 block">NVIDIA API key</label>
                <input id="pf-nv-key" type="password" className="input font-mono text-xs" autoComplete="off" spellCheck={false} placeholder={keyConfigured ? 'Key stored securely — enter a new key to replace it' : 'Paste nvapi-... key (stored in Keychain or NVIDIA_API_KEY env)'} value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
                <div className="mt-1 text-[10px] text-ink-500">Stored in the OS keychain when available, or read from NVIDIA_API_KEY. Never returned to the browser, logged or saved in SQLite.</div>
              </div>
            </div>
          )}
          {selected === 'ollama' && (
            <div className="space-y-3">
              <div className="rounded-lg border border-signal/25 bg-signal/5 p-3 text-[11px] leading-relaxed text-ink-200">
                Local Ollama only (loopback URL enforced). Install Ollama separately and pull a model, for example <code className="rounded bg-ink-800 px-1">ollama pull qwen2.5vl:7b</code>. Model downloads are several GB. Nothing leaves this Mac. Ollama is not installed by this app.
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="pf-ol-model" className="label mb-1.5 block">Ollama model</label>
                  <input id="pf-ol-model" className="input font-mono text-xs" list="ollama-models" value={form.model || ''} onChange={(e) => setForm((f: any) => ({ ...f, model: e.target.value }))} placeholder="qwen2.5vl:7b" />
                  <datalist id="ollama-models">{(selectedInfo?.models || []).map((m: string) => <option key={m} value={m} />)}</datalist>
                </div>
                <div>
                  <label htmlFor="pf-ol-url" className="label mb-1.5 block">Ollama base URL (loopback only)</label>
                  <input id="pf-ol-url" className="input font-mono text-xs" value={form.base_url || ''} onChange={(e) => setForm((f: any) => ({ ...f, base_url: e.target.value }))} placeholder="http://127.0.0.1:11434" />
                </div>
              </div>
              <Toggle checked={!!form.supports_vision} onChange={(v) => setForm((f: any) => ({ ...f, supports_vision: v }))} label="Model supports vision" description="Enable only if the pulled Ollama model accepts images. Used for reference images and inventory observation." />
            </div>
          )}
          {selected === 'openai_compatible' && (
            <div className="space-y-3">
              <div className="rounded-lg border border-warn/30 bg-warn/5 p-3 text-[11px] leading-relaxed text-amber-100">
                Any OpenAI-compatible endpoint. Text and (only if enabled) images are sent to that provider. Its pricing, limits and privacy terms apply. You pay that provider directly. Local HTTP endpoints such as LM Studio on 127.0.0.1 are also accepted.
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="pf-oa-model" className="label mb-1.5 block">Model name</label>
                  <input id="pf-oa-model" className="input font-mono text-xs" value={form.model || ''} onChange={(e) => setForm((f: any) => ({ ...f, model: e.target.value }))} placeholder="e.g. gpt-4o-mini or local model id" />
                </div>
                <div>
                  <label htmlFor="pf-oa-url" className="label mb-1.5 block">Base URL</label>
                  <input id="pf-oa-url" className="input font-mono text-xs" value={form.base_url || ''} onChange={(e) => setForm((f: any) => ({ ...f, base_url: e.target.value }))} placeholder="https://api.openai.com/v1" />
                </div>
              </div>
              <Toggle checked={!!form.supports_vision} onChange={(v) => setForm((f: any) => ({ ...f, supports_vision: v }))} label="Model supports image input" description="Only enable if the endpoint accepts OpenAI-style image content. External image sharing must also be enabled below." />
              <div>
                <label htmlFor="pf-oa-key" className="label mb-1.5 block">API key</label>
                <input id="pf-oa-key" type="password" className="input font-mono text-xs" autoComplete="off" spellCheck={false} placeholder={keyConfigured ? 'Key stored securely — enter a new key to replace it' : 'Paste API key (stored in Keychain or MCB_OPENAI_API_KEY env)'} value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
                <div className="mt-1 text-[10px] text-ink-500">Stored in the OS keychain when available, or read from MCB_OPENAI_API_KEY. Never returned to the browser or written to logs.</div>
              </div>
            </div>
          )}

          {isExternal && (
            <div className="rounded-lg border border-warn/40 bg-warn/5 p-3">
              <Toggle checked={allowExternal} onChange={setAllowExternal} label="Allow sending reference images and screenshots to this external provider" description="Off by default. When off, no image is sent; vision analysis and inventory observation are skipped. Text prompts, plan context and chat messages are still sent to the provider when it is active." />
            </div>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="pf-temp" className="label mb-1.5 block">Temperature · {Number(temperature).toFixed(2)}</label>
              <input id="pf-temp" type="range" min="0" max="1.5" step="0.05" value={temperature} onChange={(e) => setTemperature(Number(e.target.value))} className="w-full accent-mcb-500" />
            </div>
            <div>
              <label htmlFor="pf-timeout" className="label mb-1.5 block">Request timeout (seconds)</label>
              <input id="pf-timeout" type="number" min={3} max={120} className="input" value={timeoutSeconds} onChange={(e) => setTimeoutSeconds(Math.min(120, Math.max(3, Number(e.target.value) || 45)))} />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-ink-700/60 pt-3">
            <button className="btn btn-primary" onClick={save} disabled={saving || !!busy}>{saving ? <Spinner /> : <Save size={14} />} {saving ? 'Saving…' : selected === active ? 'Save settings' : 'Activate & save'}</button>
            <button className="btn" onClick={test} disabled={testing || saving}>{testing ? <Spinner /> : <RefreshCw size={14} />} {testing ? 'Testing…' : 'Test connection'}</button>
            <span className="text-[10px] text-ink-500">Test uses the saved configuration. Save first after editing.</span>
          </div>
          {testResult && (
            <div className={`rounded-lg border px-3 py-2.5 text-xs ${testResult.ok ? 'border-signal/30 bg-signal/5 text-ink-100' : 'border-mcb-500/40 bg-mcb-500/10 text-mcb-100'}`}>
              <div className="flex flex-wrap items-center gap-1.5"><Badge tone={testResult.ok ? 'green' : 'red'}>{testResult.ok ? 'Test OK' : 'Test failed'}</Badge><span className="font-medium">{testResult.label || testResult.provider}</span>{testResult.model && <span className="font-mono text-[10px] text-ink-400">{testResult.model}</span>}{testResult.latency_ms !== undefined && <span className="font-mono text-[10px] text-ink-400">{testResult.latency_ms} ms</span>}</div>
              <div className="mt-1 break-words text-[11px] leading-relaxed">{testResult.detail || testResult.message || 'No detail returned.'}</div>
              {testResult.tested_at && <div className="mt-1 font-mono text-[10px] text-ink-500">Tested {formatDateTime(testResult.tested_at)}</div>}
            </div>
          )}
        </Panel>

        <div className="space-y-4">
          <Panel kicker="Active now" title="Runtime provider" icon={<Cpu size={15} className="text-mcb-400" />} bodyClass="p-3">
            <KV k="Provider"><span className="font-medium text-white">{provider?.active_label || '—'}</span></KV>
            <KV k="Model"><span className="font-mono text-[11px]">{provider?.active_model || '—'}</span></KV>
            <KV k="Network"><Badge tone={provider?.is_external ? 'amber' : 'green'}>{provider?.is_external ? 'External — data leaves this Mac' : 'Local / no network'}</Badge></KV>
            <KV k="Vision"><Badge tone={provider?.supports_vision ? 'cyan' : 'muted'}>{provider?.supports_vision ? 'Enabled' : 'Text only'}</Badge></KV>
            <KV k="External images"><Badge tone={provider?.allow_external_images ? 'amber' : 'green'}>{provider?.allow_external_images ? 'Allowed by you' : 'Blocked'}</Badge></KV>
            <KV k="Freebuff key"><Badge tone={provider?.keys?.freebuff && Object.values(provider.keys.freebuff).some(Boolean) ? 'green' : 'muted'}>{provider?.keys?.freebuff && Object.values(provider.keys.freebuff).some(Boolean) ? 'Stored' : 'Not set'}</Badge></KV>
            <KV k="NVIDIA key"><Badge tone={provider?.keys?.nvidia && Object.values(provider.keys.nvidia).some(Boolean) ? 'green' : 'muted'}>{provider?.keys?.nvidia && Object.values(provider.keys.nvidia).some(Boolean) ? 'Stored' : 'Not set'}</Badge></KV>
            <KV k="Custom key"><Badge tone={provider?.keys?.openai_compatible && Object.values(provider.keys.openai_compatible).some(Boolean) ? 'green' : 'muted'}>{provider?.keys?.openai_compatible && Object.values(provider.keys.openai_compatible).some(Boolean) ? 'Stored' : 'Not set'}</Badge></KV>
            <div className="mt-2 text-[10px] leading-relaxed text-ink-500">Switching providers is explicit. The app never silently falls back to a paid provider. If a provider fails, the job pauses safely and the error is shown.</div>
          </Panel>
          <Panel kicker="Privacy & cost" title="What leaves this computer" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="space-y-2 p-3 text-[11px] leading-relaxed text-ink-300">
            <p><span className="font-medium text-ink-100">Mock:</span> nothing leaves this computer. No model is called.</p>
            <p><span className="font-medium text-ink-100">Ollama:</span> requests go only to a loopback Ollama server on this Mac. Model downloads come from Ollama's model registry when you pull them.</p>
            <p><span className="font-medium text-ink-100">Freebuff official API:</span> text prompts, project context, chat messages and plan requests are sent to api.freebuff.page. Images are never sent. Usage counts against your Freebuff API key allowance; check your account for limits and any costs.</p>
            <p><span className="font-medium text-ink-100">NVIDIA NIM:</span> text prompts, project context, chat messages and plan requests are sent to integrate.api.nvidia.com. Images are sent only if the model supports vision and you enable external image sharing. The free trial tier has rate limits and NVIDIA's trial terms apply. This is a cloud service, not offline.</p>
            <p><span className="font-medium text-ink-100">Custom endpoint:</span> text is sent to the URL you configure. Images are sent only if the model supports vision and you enable external image sharing. That provider's pricing and privacy policy apply.</p>
            <p>No telemetry is sent anywhere. Screenshots, reference images, logs and checkpoints stay in the local app data folder.</p>
          </Panel>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Voice Settings

const PERSONALITIES = [
  { id: 'friendly_builder', title: 'Friendly Builder', text: 'Warm, encouraging and clear. Explains steps in plain language.' },
  { id: 'technical_architect', title: 'Technical Architect', text: 'Precise and structured. Focuses on dimensions, phases and verification.' },
  { id: 'creative_companion', title: 'Creative Companion', text: 'Idea-focused. Offers design options and visual improvements.' },
  { id: 'quiet_assistant', title: 'Quiet Assistant', text: 'Brief and minimal. Speaks only when needed.' },
];

const CONVERSATION_MODES = [
  { id: 'conversational', title: 'Conversational Mode', text: 'Responds aloud to questions and commands, and announces approvals, progress and warnings.' },
  { id: 'building_companion', title: 'Building Companion Mode', text: 'Gives useful progress updates, suggestions and approval requests without narrating every action.' },
  { id: 'quiet', title: 'Quiet Mode', text: 'Stays silent unless you address it directly or an important safety warning occurs.' },
];

export function VoiceSettingsPage({ settings, voice, onUpdateGeneral, onError }: any) {
  const s = settings || {};
  const [testText, setTestText] = useState('Plan approved. I will ask before every placement. Switch to Minecraft when the focus prompt appears.');
  const update = (patchObj: any) => onUpdateGeneral?.(patchObj);
  return (
    <div className="space-y-4">
      <div><div className="kicker">Speech input & output</div><h2 className="font-display text-xl font-bold text-white">Voice Settings</h2><p className="text-xs leading-relaxed text-ink-300">Voice uses the browser's real Web Speech API: SpeechRecognition for input and speechSynthesis for output. No prerecorded audio is used. Voice can never approve a restricted action, and a speech failure never delays Emergency Stop.</p></div>

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="panel flex items-center gap-3 p-3.5"><div className={`flex h-9 w-9 items-center justify-center rounded-lg border ${voice.sttSupported ? 'border-signal/30 bg-signal/10' : 'border-mcb-500/40 bg-mcb-500/10'}`}><Mic size={17} className={voice.sttSupported ? 'text-signal' : 'text-mcb-400'} /></div><div><div className="label">Speech recognition</div><div className="text-sm font-medium text-white">{voice.sttSupported ? 'Available in this browser' : 'Not supported'}</div><div className="text-[10px] text-ink-400">Microphone permission: {voice.permission}</div></div></div>
        <div className="panel flex items-center gap-3 p-3.5"><div className={`flex h-9 w-9 items-center justify-center rounded-lg border ${voice.ttsSupported ? 'border-signal/30 bg-signal/10' : 'border-mcb-500/40 bg-mcb-500/10'}`}><Volume2 size={17} className={voice.ttsSupported ? 'text-signal' : 'text-mcb-400'} /></div><div><div className="label">Text-to-speech</div><div className="text-sm font-medium text-white">{voice.ttsSupported ? `${voice.voices.length} system voice(s)` : 'Not supported'}</div><div className="text-[10px] text-ink-400">{voice.speaking ? 'Speaking now' : 'Idle'}</div></div></div>
        <div className="panel flex items-center gap-3 p-3.5"><div className="flex h-9 w-9 items-center justify-center rounded-lg border border-ink-600 bg-ink-800"><Shield size={17} className="text-mcb-400" /></div><div><div className="label">Voice approvals</div><div className="text-sm font-medium text-white">Never allowed</div><div className="text-[10px] text-ink-400">Use approval card buttons only</div></div></div>
      </div>

      {voice.voiceError && <ErrorBanner tone="warn" message={voice.voiceError} onDismiss={() => voice.setVoiceError('')} />}
      {!voice.sttSupported && <ErrorBanner tone="warn" message="Speech recognition is not available in this browser. Use a current Chrome or Edge browser for voice input, or type messages in the chat dock. Voice output may still work." />}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel kicker="Personality" title="AI personality" icon={<Bot size={15} className="text-mcb-400" />} bodyClass="grid gap-2 p-4 sm:grid-cols-2">
          {PERSONALITIES.map((p) => (
            <button key={p.id} type="button" onClick={() => update({ personality: p.id })} className={`rounded-xl border p-3 text-left transition ${s.personality === p.id ? 'border-mcb-500/70 bg-mcb-500/10' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
              <div className="flex items-center justify-between"><span className="text-sm font-semibold text-white">{p.title}</span>{s.personality === p.id && <Check size={14} className="text-mcb-400" />}</div>
              <div className="mt-1 text-[11px] leading-relaxed text-ink-300">{p.text}</div>
            </button>
          ))}
          <div className="text-[10px] leading-relaxed text-ink-500 sm:col-span-2">Personality and conversation settings change tone and speech only. They never change safety rules, approvals or validation.</div>
        </Panel>

        <Panel kicker="Conversation" title="Conversation mode" icon={<Sparkles size={15} className="text-mcb-400" />} bodyClass="space-y-2 p-4">
          {CONVERSATION_MODES.map((m) => (
            <button key={m.id} type="button" onClick={() => update({ conversation_mode: m.id })} className={`flex w-full items-start gap-3 rounded-xl border p-3 text-left transition ${s.conversation_mode === m.id ? 'border-mcb-500/70 bg-mcb-500/10' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
              <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${s.conversation_mode === m.id ? 'border-mcb-400 bg-mcb-500' : 'border-ink-500'}`}>{s.conversation_mode === m.id && <span className="h-1.5 w-1.5 rounded-full bg-white" />}</span>
              <span><span className="block text-sm font-semibold text-white">{m.title}</span><span className="mt-0.5 block text-[11px] leading-relaxed text-ink-300">{m.text}</span></span>
            </button>
          ))}
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel kicker="Voice input" title="Microphone & recognition" icon={<Mic size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className={`btn ${voice.listening ? 'btn-danger' : 'btn-primary'}`} onClick={() => (voice.listening ? voice.stopListening() : voice.startListening())} disabled={!voice.sttSupported}>
              <Mic size={15} /> {voice.listening ? 'Stop & send transcript' : 'Press to talk'}
            </button>
            {voice.listening && <button className="btn" onClick={voice.cancelListening}><X size={14} /> Cancel recording</button>}
            <Badge tone={voice.listening ? 'red' : 'muted'}>{voice.listening ? 'Recording' : 'Idle'}</Badge>
          </div>
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-3">
            <div className="label mb-1">Live transcription</div>
            <div className="min-h-[44px] text-sm leading-relaxed text-ink-100">{voice.transcript || (voice.listening ? 'Listening… speak clearly.' : 'Nothing recorded. Press “Press to talk”, speak, then press “Stop & send transcript”.')}</div>
            {voice.interim && <div className="mt-1 text-[11px] text-ink-400">Interim: {voice.interim}</div>}
          </div>
          <Toggle checked={!!s.continuous_listening} onChange={(v) => update({ continuous_listening: v })} label="Continuous listening (optional)" description="Automatically starts listening again after each phrase. Off by default. Only enable when you want hands-free input and can hear the assistant." disabled={!voice.sttSupported} />
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="vs-lang" className="label mb-1.5 block">Speech language</label>
              <input id="vs-lang" className="input" value={s.speech_lang || 'en-US'} onChange={(e) => update({ speech_lang: e.target.value })} placeholder="en-US" maxLength={20} />
            </div>
            <div>
              <label htmlFor="vs-length" className="label mb-1.5 block">Spoken-response length</label>
              <select id="vs-length" className="select" value={s.spoken_length || 'normal'} onChange={(e) => update({ spoken_length: e.target.value })}>
                <option value="short">Short — key points only</option>
                <option value="normal">Normal</option>
                <option value="detailed">Detailed</option>
              </select>
            </div>
          </div>
          <div className="rounded-lg border border-ink-700 bg-ink-900/50 p-3 text-[11px] leading-relaxed text-ink-300">
            <span className="font-medium text-ink-100">How uncertain speech is handled:</span> the browser reports a confidence value with each transcript. If confidence is below 60%, the assistant asks you to clarify before taking any consequential action. Voice commands go through the same project-aware chat as typed text. Voice can pause or stop building, but it can never approve a restricted action.
          </div>
          <div className="rounded-lg border border-warn/25 bg-warn/5 p-3 text-[11px] leading-relaxed text-amber-100">
            <span className="font-medium">Privacy:</span> browser speech recognition may send audio to the browser vendor's speech service (for example Google or Microsoft), depending on the browser. This app does not store audio. Only the final transcript is saved in the local chat log. Speech synthesis uses your operating system's voices and works offline in most browsers.
          </div>
        </Panel>

        <Panel kicker="Voice output" title="Text-to-speech" icon={<Volume2 size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={`btn ${voice.speaking ? 'btn-danger' : ''}`} onClick={voice.stopSpeaking} disabled={!voice.speaking}><Square size={14} /> Stop Speaking</button>
            <button type="button" className="btn" onClick={() => voice.speak(testText)} disabled={!voice.ttsSupported || s.voice_muted || !s.voice_tts_enabled}><Volume2 size={14} /> Speak test</button>
            <Badge tone={voice.speaking ? 'red' : 'muted'}>{voice.speaking ? 'Speaking…' : 'Idle'}</Badge>
            <button type="button" className={`btn btn-sm ${s.voice_muted ? 'border-mcb-500/50 text-mcb-200' : ''}`} onClick={() => update({ voice_muted: !s.voice_muted })}>{s.voice_muted ? <VolumeX size={13} /> : <Volume2 size={13} />} {s.voice_muted ? 'Unmute' : 'Mute'}</button>
          </div>
          <Toggle checked={!!s.voice_tts_enabled} onChange={(v) => update({ voice_tts_enabled: v })} label="Enable text-to-speech" description="Uses the browser's real speechSynthesis engine. No prerecorded notifications." disabled={!voice.ttsSupported} />
          <Toggle checked={!!s.voice_auto_speak} onChange={(v) => update({ voice_auto_speak: v })} label="Speak replies, progress, suggestions and warnings" description="New speech cancels stale speech first. The assistant never speaks over itself. Stop Speaking cancels audio only." disabled={!voice.ttsSupported} />
          <div>
            <label htmlFor="vs-voice" className="label mb-1.5 block">Voice selection ({voice.voices.length} available)</label>
            <select id="vs-voice" className="select" value={s.voice_name || ''} onChange={(e) => update({ voice_name: e.target.value })}>
              <option value="">System default for language</option>
              {voice.voices.map((v: SpeechSynthesisVoice) => <option key={v.name} value={v.name}>{v.name} — {v.lang}{v.localService ? ' (local)' : ''}</option>)}
            </select>
            <div className="mt-1 text-[10px] text-ink-500">Voices come from your browser and operating system. Some voices may be network-based depending on the OS.</div>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="vs-rate" className="label mb-1.5 block">Rate · {Number(s.voice_rate ?? 1).toFixed(2)}</label>
              <input id="vs-rate" type="range" min="0.5" max="2" step="0.05" value={s.voice_rate ?? 1} onChange={(e) => update({ voice_rate: Number(e.target.value) })} className="w-full accent-mcb-500" />
            </div>
            <div>
              <label htmlFor="vs-pitch" className="label mb-1.5 block">Pitch · {Number(s.voice_pitch ?? 1).toFixed(2)}</label>
              <input id="vs-pitch" type="range" min="0.5" max="2" step="0.05" value={s.voice_pitch ?? 1} onChange={(e) => update({ voice_pitch: Number(e.target.value) })} className="w-full accent-mcb-500" />
            </div>
            <div>
              <label htmlFor="vs-volume" className="label mb-1.5 block">Volume · {Math.round(Number(s.voice_volume ?? 1) * 100)}%</label>
              <input id="vs-volume" type="range" min="0" max="1" step="0.05" value={s.voice_volume ?? 1} onChange={(e) => update({ voice_volume: Number(e.target.value) })} className="w-full accent-mcb-500" />
            </div>
          </div>
          <div>
            <label htmlFor="vs-test" className="label mb-1.5 block">Test sentence</label>
            <textarea id="vs-test" className="textarea min-h-[64px] text-xs" value={testText} onChange={(e) => setTestText(e.target.value)} maxLength={500} />
          </div>
          <div className="rounded-lg border border-ink-700 bg-ink-900/50 p-3 text-[11px] leading-relaxed text-ink-300">
            <span className="font-medium text-ink-100">Three separate controls:</span> <span className="text-ink-100">Stop Speaking</span> cancels audio playback only. <span className="text-ink-100">Pause</span> stops new automation actions and releases held inputs. <span className="text-ink-100">STOP</span> emergency-stops automation, cancels queued actions and latches off. A speech failure never delays Stop.
          </div>
        </Panel>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Settings

export function SettingsPage({ app, settings, controller, onUpdateGeneral, onOpenCalibration, onUnpair, onClearLogs, onError, onToast, project }: any) {
  const s = settings || {};
  const [form, setForm] = useState<any>({
    suggestion_interval_seconds: s.suggestion_interval_seconds ?? 300,
    screenshot_interval_seconds: s.screenshot_interval_seconds ?? 1.0,
    browser_disconnect_grace_seconds: s.browser_disconnect_grace_seconds ?? '',
    screenshot_retention: s.screenshot_retention ?? '',
    selected_game_app: s.selected_game_app ?? '',
  });
  const [backendChoice, setBackendChoice] = useState<string>(app?.backend || 'macos');
  const [saving, setSaving] = useState(false);
  const [localError, setLocalError] = useState('');
  const [restartNote, setRestartNote] = useState('');
  const [runningApps, setRunningApps] = useState<Array<{name: string; bundle_id: string}>>([]);

  useEffect(() => {
    setForm({
      suggestion_interval_seconds: s.suggestion_interval_seconds ?? 300,
      screenshot_interval_seconds: s.screenshot_interval_seconds ?? 1.0,
      browser_disconnect_grace_seconds: s.browser_disconnect_grace_seconds ?? '',
      screenshot_retention: s.screenshot_retention ?? '',
      selected_game_app: s.selected_game_app ?? '',
    });
    setBackendChoice(app?.backend || 'macos');
  }, [s.suggestion_interval_seconds, s.screenshot_interval_seconds, s.browser_disconnect_grace_seconds, s.screenshot_retention, app?.backend, s.selected_game_app]);

  useEffect(() => {
    get('/running-apps').then((data: any) => setRunningApps(Array.isArray(data?.apps) ? data.apps : [])).catch(() => setRunningApps([]));
  }, []);

  const save = async () => {
    setLocalError('');
    setSaving(true);
    try {
      const payload: any = {
        suggestion_interval_seconds: Math.min(3600, Math.max(0, Math.floor(Number(form.suggestion_interval_seconds) || 0))),
        screenshot_interval_seconds: Math.min(10, Math.max(0.5, Number(form.screenshot_interval_seconds) || 1)),
      };
      if (form.browser_disconnect_grace_seconds !== '' && form.browser_disconnect_grace_seconds !== null) payload.browser_disconnect_grace_seconds = Math.min(60, Math.max(2, Number(form.browser_disconnect_grace_seconds)));
      if (form.screenshot_retention !== '' && form.screenshot_retention !== null) payload.screenshot_retention = Math.min(500, Math.max(10, Math.floor(Number(form.screenshot_retention))));
      payload.selected_game_app = form.selected_game_app; // save the selected app name
      const res = await patch('/settings', payload);
      setRestartNote(res.restart_required ? 'Saved. Restart the controller to apply the backend change.' : '');
      onToast?.('Settings saved.');
      await onUpdateGeneral?.(null, true);
    } catch (err: any) {
      setLocalError(err?.message || 'Could not save settings.');
    } finally {
      setSaving(false);
    }
  };

  const changeBackend = async (value: string) => {
    setBackendChoice(value);
    setLocalError('');
    try {
      const res = await patch('/settings', { controller_backend: value });
      setRestartNote(res.restart_required ? `Saved. Restart the controller to switch to the ${value === 'fake' ? 'simulated' : 'macOS'} backend.` : 'Backend already active.');
      onToast?.(res.restart_required ? 'Backend choice saved. Restart the controller to apply it.' : 'Backend already active.');
      await onUpdateGeneral?.(null, true);
    } catch (err: any) {
      setLocalError(err?.message || 'Could not change backend.');
    }
  };

  const selectGameApp = (value: string) => {
    setForm((f: any) => ({ ...f, selected_game_app: value }));
  };

  const perms = controller?.permissions || {};
  return (
    <div className="space-y-4">
      <div><div className="kicker">Controller & safety</div><h2 className="font-display text-xl font-bold text-white">Settings</h2><p className="text-xs text-ink-300">Local controller configuration. Changes are saved in local SQLite storage. No settings are sent to any external service.</p></div>
      {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
      {restartNote && <ErrorBanner tone="warn" message={restartNote} onDismiss={() => setRestartNote('')} />}

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel kicker="Automation" title="Timing & retention" icon={<RefreshCw size={15} className="text-mcb-400" />} bodyClass="space-y-4 p-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="set-sugg" className="label mb-1.5 block">Suggestion review interval (seconds)</label>
              <input id="set-sugg" type="number" min={0} max={3600} className="input" value={form.suggestion_interval_seconds} onChange={(e) => setForm((f: any) => ({ ...f, suggestion_interval_seconds: e.target.value }))} />
              <div className="mt-1 text-[10px] text-ink-500">Event-driven reviews are deduplicated. 0 disables automatic interval reviews; manual “Review now” still works.</div>
            </div>
            <div>
              <label htmlFor="set-shot" className="label mb-1.5 block">Screenshot refresh interval (seconds)</label>
              <input id="set-shot" type="number" min={0.5} max={10} step={0.1} className="input" value={form.screenshot_interval_seconds} onChange={(e) => setForm((f: any) => ({ ...f, screenshot_interval_seconds: e.target.value }))} />
              <div className="mt-1 text-[10px] text-ink-500">Minimum time between controller captures. Captures happen during job actions and on manual request, not continuously while idle.</div>
            </div>
            <div>
              <label htmlFor="set-grace" className="label mb-1.5 block">Browser disconnect grace (seconds)</label>
              <input id="set-grace" type="number" min={2} max={60} className="input" placeholder="Default: 6" value={form.browser_disconnect_grace_seconds} onChange={(e) => setForm((f: any) => ({ ...f, browser_disconnect_grace_seconds: e.target.value }))} />
              <div className="mt-1 text-[10px] text-ink-500">If every live browser disconnects for longer than this, automation pauses safely. Leave blank for the default (6 s).</div>
            </div>
            <div>
              <label htmlFor="set-ret" className="label mb-1.5 block">Screenshot retention (per project)</label>
              <input id="set-ret" type="number" min={10} max={500} className="input" placeholder="Default: 80" value={form.screenshot_retention} onChange={(e) => setForm((f: any) => ({ ...f, screenshot_retention: e.target.value }))} />
              <div className="mt-1 text-[10px] text-ink-500">Older screenshots are deleted from disk beyond this count. Checkpoints keep their referenced screenshot until pruned.</div>
            </div>
          </div>
          <button className="btn btn-primary" onClick={save} disabled={saving}>{saving ? <Spinner /> : <Save size={14} />} {saving ? 'Saving…' : 'Save timing settings'}</button>
        </Panel>

        <Panel kicker="GUI backend" title="Controller backend" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-3 text-[11px] leading-relaxed text-ink-300">
            <div className="font-medium text-ink-100">Active: {app?.backend_label || app?.backend}</div>
            <div className="mt-1">The macOS backend uses PyAutoGUI for real screenshots and visible mouse/keyboard input. The simulated backend draws a watermarked fake screen and never touches the OS. It exists for tests and demos.</div>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {[{ id: 'macos', title: 'macOS GUI backend', text: 'Real Minecraft window. Needs Screen Recording and Accessibility permissions.' }, { id: 'fake', title: 'Simulated backend', text: 'Clearly watermarked fake screen. No real input. For tests and demos.' }].map((b) => (
              <button key={b.id} type="button" onClick={() => changeBackend(b.id)} className={`rounded-xl border p-3 text-left transition ${backendChoice === b.id ? 'border-mcb-500/70 bg-mcb-500/10' : 'border-ink-700 bg-ink-900/50 hover:border-ink-500'}`}>
                <div className="flex items-center justify-between"><span className="text-sm font-semibold text-white">{b.title}</span>{backendChoice === b.id && <Check size={14} className="text-mcb-400" />}</div>
                <div className="mt-1 text-[11px] leading-relaxed text-ink-300">{b.text}</div>
              </button>
            ))}
          </div>
          <div className="text-[10px] leading-relaxed text-ink-500">Changing the backend is saved now and applies after the controller restarts. The controller never switches backends silently. Environment variable MCB_BACKEND=fake forces the simulated backend at startup.</div>
          <div className="divider" />
          <div className="space-y-0.5">
            <KV k="Platform">{perms.platform || '—'}</KV>
            <KV k="Screen Recording"><Badge tone={perms.screen_recording ? 'green' : 'red'}>{perms.screen_recording ? 'Allowed' : 'Missing'}</Badge></KV>
            <KV k="Accessibility"><Badge tone={perms.accessibility ? 'green' : 'red'}>{perms.accessibility ? 'Allowed' : 'Missing'}</Badge></KV>
            <KV k="Global emergency hotkey">{controller?.hotkey?.available ? <Badge tone="green">{controller.hotkey.label}</Badge> : <span className="text-warn">Not armed — web STOP still works</span>}</KV>
            <KV k="Minecraft app names"><span className="font-mono text-[10px]">{(app?.game_app_names || ['Minecraft']).join(', ')}</span></KV>
          </div>
          {!app?.simulated && (!perms.screen_recording || !perms.accessibility) && (
            <div className="rounded-lg border border-warn/40 bg-warn/10 p-3 text-[11px] leading-relaxed text-amber-50">
              <AlertTriangle size={13} className="mr-1 inline text-warn" />
              Open System Settings → Privacy & Security. Add the app that launches the controller (Terminal, iTerm, or your Python launcher) to <span className="font-medium">Screen Recording</span> and <span className="font-medium">Accessibility</span>. Restart the controller after granting. The controller cannot capture or send input without both.
            </div>
          )}
        </Panel>

        <Panel kicker="Automation" title="Game app selector" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
          <div className="grid gap-2 sm:grid-cols-2">
            <div>
              <label htmlFor="set-game-app" className="label mb-1.5 block">Selected game app</label>
              <select id="set-game-app" className="input" onChange={(e) => selectGameApp(e.target.value)}>
                <option value="">Auto-detect (default)</option>
                {runningApps.map(app => (
                  <option key={app.name} value={app.name}>{app.name}</option>
                ))}
              </select>
              <div className="mt-1 text-[10px] text-ink-500">If set, the controller will look for this app name instead of auto-detecting. Changes apply after restart.</div>
            </div>
            <div>
              <button className="btn btn-secondary" onClick={() => get('/running-apps').then((data: any) => { setRunningApps(Array.isArray(data?.apps) ? data.apps : []); }).catch(() => setRunningApps([]))} disabled={!controller}>List running apps</button>
            </div>
          </div>
          <div className="text-[10px] leading-relaxed text-ink-500">After selecting an app, restart the controller for the change to take effect.</div>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel kicker="Creative inventory" title="Calibration" icon={<Camera size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
          <div className="grid gap-2 sm:grid-cols-2">
            {(['creative_search', 'creative_first_result'] as const).map((name) => {
              const pt = controller?.calibration?.[name];
              return (
                <div key={name} className="flex items-center justify-between gap-2 rounded-lg border border-ink-700 bg-ink-900/50 px-3 py-2">
                  <div><div className="text-xs font-medium text-white">{name === 'creative_search' ? 'Creative search box' : 'Creative first result'}</div><div className="font-mono text-[10px] text-ink-400">{pt ? `(${pt.x.toFixed(4)}, ${pt.y.toFixed(4)})` : 'Not calibrated'}</div></div>
                  <Badge tone={pt ? 'green' : 'amber'}>{pt ? 'Saved' : 'Required'}</Badge>
                </div>
              );
            })}
          </div>
          <div className="text-[11px] leading-relaxed text-ink-300">Calibration tells the controller where the Creative search box and first search result appear in the game window. It is required before Creative block selection can run. Recalibrate if the window size, resolution or GUI scale changes.</div>
          <button className="btn btn-primary" onClick={onOpenCalibration}><Camera size={14} /> Open calibration overlay</button>
        </Panel>

        <Panel kicker="Security & data" title="Session, logs & privacy" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-4">
          <div className="space-y-0.5">
            <KV k="Binding"><span className="font-mono text-[10px]">127.0.0.1 only (loopback)</span></KV>
            <KV k="Session"><span>HttpOnly cookie + CSRF header + Origin checks</span></KV>
            <KV k="Remote access"><Badge tone="green">Not enabled</Badge></KV>
            <KV k="Secrets"><span>OS keychain / env only — never in browser storage, logs or SQLite</span></KV>
            <KV k="Telemetry"><Badge tone="green">None</Badge></KV>
            <KV k="Local data"><span>SQLite database, reference images, screenshots and logs stay in the local app data folder</span></KV>
          </div>
          <div className="flex flex-wrap gap-2 border-t border-ink-700/60 pt-3">
            <button className="btn" onClick={onUnpair}><LogOut size={14} /> Unpair this browser</button>
            <button className="btn border-mcb-500/40 text-mcb-200 hover:bg-mcb-500/10" onClick={() => onClearLogs?.(project?.id)} disabled={!project} title={project ? `Delete activity logs for ${project.name}` : 'Select a project first'}><Trash2 size={14} /> Clear project logs</button>
          </div>
          <div className="text-[10px] leading-relaxed text-ink-500">Unpairing revokes this browser session. To pair again, use the pairing code in the controller terminal or pairing_code.txt. Deleting logs does not delete plans, checkpoints or screenshots.</div>
        </Panel>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Logs & Checkpoints

export function LogsPage({ logs, logsBusy, onRefreshLogs, detail, project, onOpenRecovery, onOpenScreenshot, onClearLogs, onError, onToast }: any) {
  const [level, setLevel] = useState('all');
  const [category, setCategory] = useState('all');
  const [search, setSearch] = useState('');
  const [copied, setCopied] = useState(false);
  const [clearing, setClearing] = useState(false);
  const categories = useMemo(() => Array.from(new Set<string>((logs || []).map((l: any) => String(l.category || 'general')))).sort(), [logs]);
  const filtered = useMemo(() => (logs || [])
    .filter((l: any) => (project ? l.project_id === project.id || !l.project_id : true))
    .filter((l: any) => level === 'all' || l.level === level)
    .filter((l: any) => category === 'all' || l.category === category)
    .filter((l: any) => !search.trim() || l.message.toLowerCase().includes(search.trim().toLowerCase())), [logs, project, level, category, search]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(filtered.map((l: any) => `${l.ts} [${l.level.toUpperCase()}] [${l.category}] ${l.message}`).join('\n'));
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };

  const clear = async () => {
    if (!project) return;
    if (!window.confirm(`Delete activity logs for “${project.name}”? Plans, checkpoints and screenshots are kept.`)) return;
    setClearing(true);
    try {
      await onClearLogs?.(project.id);
      onToast?.('Project activity logs deleted.');
    } catch (err: any) {
      onError?.(err?.message || 'Could not clear logs.');
    } finally {
      setClearing(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div><div className="kicker">Diagnostics & recovery</div><h2 className="font-display text-xl font-bold text-white">Logs & Checkpoints</h2><p className="text-xs text-ink-300">Timestamped activity for diagnostics. Credentials, tokens and API keys are never logged. This console is not a shell.</p></div>
        <div className="flex flex-wrap gap-1.5">
          <button className="btn btn-sm" onClick={onRefreshLogs} disabled={logsBusy}>{logsBusy ? <Spinner /> : <RefreshCw size={13} />} Refresh</button>
          <button className="btn btn-sm" onClick={copy}><ClipboardCopy size={13} /> {copied ? 'Copied' : 'Copy visible'}</button>
          <button className="btn btn-sm" onClick={() => downloadLogs(project?.id || null, 'txt').catch((e) => onError?.(e.message))}><Download size={13} /> Export .txt</button>
          <button className="btn btn-sm" onClick={() => downloadLogs(project?.id || null, 'ndjson').catch((e) => onError?.(e.message))}><Download size={13} /> Export .ndjson</button>
          <button className="btn btn-sm border-mcb-500/40 text-mcb-200" onClick={clear} disabled={!project || clearing}>{clearing ? <Spinner /> : <Trash2 size={13} />} Clear project logs</button>
        </div>
      </div>

      <Panel kicker="Activity console" title={`${filtered.length} entries${project ? ` · ${project.name} + controller` : ''}`} icon={<ScrollText size={15} className="text-mcb-400" />} bodyClass="p-0">
        <div className="flex flex-wrap items-center gap-1.5 border-b border-ink-700/60 px-3 py-2">
          <select className="select w-auto py-1 text-xs" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Filter level"><option value="all">All levels</option><option value="info">Info</option><option value="success">Success</option><option value="warn">Warning</option><option value="error">Error</option></select>
          <select className="select w-auto py-1 text-xs" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter category"><option value="all">All categories</option>{categories.map((c) => <option key={c} value={c}>{c}</option>)}</select>
          <input className="input w-44 py-1 text-xs sm:w-64" placeholder="Search messages…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search logs" />
        </div>
        <div className="max-h-[460px] overflow-y-auto bg-[#08090c] px-3 py-2 font-mono text-[11px] leading-relaxed">
          {filtered.length === 0 ? <div className="py-8 text-center font-sans text-xs text-ink-400">No log entries match these filters.</div> : filtered.map((l: any, i: number) => (
            <div key={l.id ?? i} className="flex gap-2 border-b border-ink-800/50 py-1 last:border-0">
              <span className="shrink-0 text-ink-500">{formatTime(l.ts)}</span>
              <span className={`w-14 shrink-0 uppercase ${l.level === 'error' ? 'text-mcb-300' : l.level === 'warn' ? 'text-warn' : l.level === 'success' ? 'text-signal' : 'text-sky-300'}`}>{l.level}</span>
              <span className="w-20 shrink-0 truncate text-ink-400">{l.category}</span>
              <span className="min-w-0 flex-1 break-words text-ink-100">{l.message}</span>
            </div>
          ))}
        </div>
      </Panel>

      <Panel kicker="Recovery" title={`Checkpoints${project ? ` · ${project.name}` : ''}`} icon={<Save size={15} className="text-mcb-400" />} bodyClass="p-3">
        {detail?.recovery && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2.5 text-xs text-amber-50">
            <div><span className="font-semibold">Recovery available.</span> Job {detail.recovery.job.id} is {detail.recovery.job.status}. Nothing resumes automatically.</div>
            <button className="btn btn-sm border-warn/50 bg-warn/20 text-amber-50" onClick={() => onOpenRecovery(detail.recovery)}><RotateCcw size={13} /> Review recovery</button>
          </div>
        )}
        {!detail?.checkpoints?.length ? (
          <div className="py-4 text-center text-xs text-ink-400">No checkpoints yet. A checkpoint is saved after each verified step and on pause or stop.</div>
        ) : (
          <div className="space-y-2">
            {detail.checkpoints.map((cp: any) => (
              <div key={cp.id} className="rounded-lg border border-ink-700 bg-ink-900/50 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="muted">v{cp.version || 1}</Badge>
                  <span className="min-w-0 flex-1 truncate text-xs font-medium text-white">{cp.last_verified_action || 'Checkpoint before first verified action'}</span>
                  <span className="font-mono text-[10px] text-ink-400">{formatDateTime(cp.timestamp)}</span>
                  {cp.screenshot_id && <button className="btn btn-sm" onClick={() => onOpenScreenshot?.({ id: cp.screenshot_id, label: 'Checkpoint screenshot', created_at: cp.timestamp, simulated: false, width: 0, height: 0 })}><Camera size={12} /> View screenshot</button>}
                </div>
                <div className="mt-2 grid gap-x-4 gap-y-1 text-[11px] text-ink-300 sm:grid-cols-2 lg:grid-cols-4">
                  <div><span className="label mr-1">Job</span><span className="font-mono text-[10px] text-ink-100">{cp.job_id}</span></div>
                  <div><span className="label mr-1">Mode</span><span className="text-ink-100">{cp.mode}</span></div>
                  <div><span className="label mr-1">Phase</span><span className="font-mono text-[10px] text-ink-100">{cp.phase_id || '—'}</span></div>
                  <div><span className="label mr-1">Safety</span><span className="font-mono text-[10px] text-ink-100">{cp.safety_state || '—'}</span></div>
                  <div><span className="label mr-1">Steps</span><span className="text-ink-100">{cp.completed_step_ids?.length || 0} completed · {cp.remaining_step_ids?.length || 0} remaining</span></div>
                  <div><span className="label mr-1">Pending approvals</span><span className="text-ink-100">{cp.pending_approvals?.length || 0}</span></div>
                  <div><span className="label mr-1">Health / hunger</span><span className="text-ink-100">{obsText(cp.observations?.health)} / {obsText(cp.observations?.hunger)}</span></div>
                  <div><span className="label mr-1">Position</span><span className="text-ink-100">{obsText(cp.observations?.position)}</span></div>
                </div>
                {cp.verification?.detail && <div className="mt-1.5 rounded border border-ink-700 bg-ink-900/60 px-2 py-1.5 text-[10px] leading-relaxed text-ink-300">Last verification: {cp.verification.detail}</div>}
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
