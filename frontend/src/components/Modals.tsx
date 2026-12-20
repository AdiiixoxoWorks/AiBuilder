import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Camera,
  Check,
  Crosshair,
  GitBranch,
  Image as ImageIcon,
  Pencil,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
  Trash2,
  Wand2,
} from 'lucide-react';
import { del, formatDateTime, formatTime, get, patch, post, put, screenshotUrl } from '../api';
import { Badge, ErrorBanner, KV, Modal, RiskBadge, Spinner, Th, Td, obsText } from '../ui';

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="label mb-1">{label}</div>
      <div className="text-[13px] leading-relaxed text-ink-100">{children}</div>
    </div>
  );
}

function ListBlock({ items }: { items?: string[] }) {
  if (!items || items.length === 0) return <span className="text-ink-400">None listed.</span>;
  return <ul className="list-disc space-y-1 pl-4">{items.map((it, i) => <li key={i}>{it}</li>)}</ul>;
}

export function PlanReviewModal({ open, detail, busy, setBusy, onClose, onRefreshAll, onError, onToast }: any) {
  const plan = detail?.plan;
  const project = detail?.project;
  const [tab, setTab] = useState<'review' | 'revise' | 'edit'>('review');
  const [approveNote, setApproveNote] = useState('');
  const [instruction, setInstruction] = useState('');
  const [localError, setLocalError] = useState('');
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<any>({});
  const lastVersionRef = useRef<string>('');

  useEffect(() => {
    if (open && plan) {
      const key = `${plan.id}:${plan.version}:${plan.status}`;
      if (lastVersionRef.current !== key) {
        lastVersionRef.current = key;
        setForm({
          title: plan.title || '',
          interpretation: plan.design_interpretation || '',
          style: detail?.project?.style || '',
          footprint_w: plan.dimensions?.width || 7,
          footprint_d: plan.dimensions?.depth || 7,
          height: plan.dimensions?.height || 5,
          palette_names: (plan.palette || []).map((p: any) => p.material).join(', '),
          notes: '',
        });
      }
      setLocalError('');
    }
  }, [open, plan?.id, plan?.version, plan?.status]);

  if (!plan) return null;
  const activeJob = !!detail?.active_job;
  const locked = activeJob || !!busy;
  const dims = plan.dimensions || {};

  const approve = async () => {
    setLocalError('');
    setBusy?.('approve-plan');
    try {
      await post(`/projects/${project.id}/plan/approve`, { note: approveNote.trim() }, { timeoutMs: 60000 });
      onToast?.('Plan approved. This covers only this plan version. Placements, removals, mining and guided aim still ask for approval when proposed.');
      setApproveNote('');
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Approval failed.');
    } finally {
      setBusy?.(null);
    }
  };

  const revise = async () => {
    if (instruction.trim().length < 2) {
      setLocalError('Explain what to change first, for example: “Make the roof taller and add red accents”.');
      return;
    }
    setLocalError('');
    setBusy?.('revise-plan');
    try {
      await post(`/projects/${project.id}/plan/revise`, { instruction: instruction.trim() }, { timeoutMs: 0 });
      setInstruction('');
      onToast?.('Plan revised. The new version is a draft and needs review and approval again.');
      setTab('review');
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Revision failed.');
    } finally {
      setBusy?.(null);
    }
  };

  const saveEdits = async () => {
    setLocalError('');
    const body: any = {};
    if (form.title && form.title !== plan.title) body.title = form.title;
    if (form.interpretation !== (plan.design_interpretation || '')) body.interpretation = form.interpretation;
    if (form.style !== (detail?.project?.style || '')) body.style = form.style;
    if (Number(form.footprint_w) !== dims.width) body.footprint_w = Number(form.footprint_w);
    if (Number(form.footprint_d) !== dims.depth) body.footprint_d = Number(form.footprint_d);
    if (Number(form.height) !== dims.height) body.height = Number(form.height);
    const paletteNames = String(form.palette_names || '').split(',').map((s) => s.trim()).filter(Boolean);
    if (paletteNames.join('|') !== (plan.palette || []).map((p: any) => p.material).join('|')) body.palette_names = paletteNames;
    if (form.notes && form.notes.trim()) body.notes = form.notes.trim();
    if (Object.keys(body).length === 0) {
      setLocalError('No changes to save.');
      return;
    }
    setBusy?.('patch-plan');
    try {
      await patch(`/projects/${project.id}/plan`, body);
      setEditing(false);
      onToast?.('Plan edited. Approval was reset; review and approve the new version.');
      setTab('review');
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Could not save plan edits.');
    } finally {
      setBusy?.(null);
    }
  };

  const tabs = [
    { id: 'review', label: 'Review plan', icon: <GitBranch size={13} /> },
    { id: 'revise', label: 'Revise with AI', icon: <Wand2 size={13} /> },
    { id: 'edit', label: 'Manual edit', icon: <Pencil size={13} /> },
  ];

  return (
    <Modal
      open={open}
      onClose={onClose}
      wide
      kicker={`Plan v${plan.version} · ${plan.mode} · ${plan.status}`}
      title={plan.title}
      subtitle={`Generated by ${plan.provider_used}. Approximate dimensions ${dims.width}×${dims.depth}×${dims.height}. Nothing runs until you approve this version, press Start, and confirm the worksite.`}
      footer={
        <>
          <div className="mr-auto flex items-center gap-1.5 text-[11px] text-ink-400">
            {activeJob ? <span className="text-warn">A job is active or paused. Stop it before approving or editing the plan.</span> : <span>Approval resets whenever the plan is revised or edited.</span>}
          </div>
          <button className="btn" onClick={onClose}>Close</button>
          {plan.status === 'draft' && tab === 'review' && (
            <>
              <input className="input hidden w-48 py-1.5 text-xs sm:block" placeholder="Approval note (optional)" value={approveNote} onChange={(e) => setApproveNote(e.target.value)} maxLength={500} aria-label="Approval note" />
              <button className="btn btn-primary" onClick={approve} disabled={locked}><Check size={14} /> {busy === 'approve-plan' ? 'Approving…' : 'Approve plan'}</button>
            </>
          )}
        </>
      }
    >
      <div className="mb-4 flex items-center gap-1 overflow-x-auto border-b border-ink-700/70">
        {tabs.map((t) => (
          <button key={t.id} className={`tab-btn ${tab === t.id ? 'tab-btn-active' : ''}`} onClick={() => { setTab(t.id as any); setLocalError(''); }}>
            {t.icon} {t.label}
          </button>
        ))}
        <span className="ml-auto pr-1">{plan.status === 'approved' ? <Badge tone="green">Approved v{plan.version}</Badge> : plan.status === 'completed' ? <Badge tone="cyan">Completed</Badge> : <Badge tone="amber">Draft — needs approval</Badge>}</span>
      </div>

      {localError && <div className="mb-3"><ErrorBanner message={localError} onDismiss={() => setLocalError('')} /></div>}
      {activeJob && <div className="mb-3"><ErrorBanner message="A job is active or paused for this project. Plan changes are locked until you stop it." tone="warn" /></div>}

      {tab === 'review' && (
        <div className="space-y-5">
          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Design interpretation"><p>{plan.design_interpretation}</p></Field>
            <div className="space-y-3">
              <Field label="Layout"><p>{plan.layout}</p></Field>
              <Field label="Entrance"><p>{plan.entrance}</p></Field>
            </div>
            <Field label="Structural elements"><ListBlock items={plan.structural_elements} /></Field>
            <Field label="Roof geometry"><p>{plan.roof}</p></Field>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <div className="label mb-1.5">Palette & hotbar plan</div>
              <div className="overflow-x-auto rounded-lg border border-ink-700">
                <table className="w-full border-collapse">
                  <thead className="bg-ink-900/70"><tr><Th>Slot</Th><Th>Block</Th><Th>Role</Th><Th>Use notes</Th></tr></thead>
                  <tbody>
                    {(plan.palette || []).map((p: any) => (
                      <tr key={p.minecraft_id || p.material} className="border-t border-ink-700/60">
                        <Td className="font-mono text-mcb-300">{plan.mode === 'creative' ? p.creative_slot : p.survival_slot}</Td>
                        <Td><div className="font-medium text-white">{p.material}</div><div className="font-mono text-[10px] text-ink-500">{p.minecraft_id}</div></Td>
                        <Td><Badge tone="muted">{p.role}</Badge></Td>
                        <Td className="text-ink-300">{p.notes}</Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="space-y-4">
              <Field label="Dependencies"><ListBlock items={plan.dependencies} /></Field>
              <Field label="Tools & equipment"><ListBlock items={plan.tools_equipment} /></Field>
              <Field label="Visual verification criteria"><ListBlock items={plan.verification_criteria} /></Field>
            </div>
          </div>

          {plan.materials?.length > 0 && (
            <div>
              <div className="label mb-1.5">Exact materials from blueprint ({plan.materials.filter((m: any) => m.role === 'finish').length} finish · {plan.materials.filter((m: any) => m.role !== 'finish').length} inputs)</div>
              <div className="max-h-64 overflow-auto rounded-lg border border-ink-700">
                <table className="w-full min-w-[720px] border-collapse">
                  <thead className="sticky top-0 bg-ink-900/95"><tr><Th>Material</Th><Th>Role</Th><Th className="text-right">Required estimate</Th><Th>Substitutes</Th><Th>Intended use</Th></tr></thead>
                  <tbody>
                    {plan.materials.map((m: any) => (
                      <tr key={m.id} className="border-t border-ink-700/60">
                        <Td><div className="font-medium text-white">{m.name}</div><div className="font-mono text-[10px] text-ink-500">{m.material_id}</div></Td>
                        <Td><Badge tone={m.role === 'finish' ? 'amber' : 'muted'}>{m.role}</Badge>{m.requires_approval && <div className="mt-0.5"><Badge tone="red">restricted</Badge></div>}</Td>
                        <Td className="text-right font-mono">{m.required}{m.reserve > 0 ? <div className="text-[10px] text-ink-500">incl. reserve {m.reserve}</div> : null}</Td>
                        <Td className="text-ink-300">{(m.substitutes || []).map((s: any) => s.name).join(', ') || '—'}</Td>
                        <Td className="text-ink-300">{m.intended_use}</Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-1 text-[10px] text-ink-500">Finish quantities are exact voxel counts from the current validated blueprint; input lines are support materials. Optional reserves are listed separately. Survival counts are tracked in the Materials console.</div>
            </div>
          )}

          <div>
            <div className="label mb-1.5">Construction phases</div>
            <div className="space-y-1.5">
              {(plan.phases || []).map((p: any) => (
                <div key={p.id} className="flex items-start gap-3 rounded-lg border border-ink-700 bg-ink-900/50 px-3 py-2">
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded bg-ink-700 font-mono text-[10px] text-ink-200">{p.order}</span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5"><span className="text-xs font-semibold text-white">{p.title}</span><Badge tone={p.status === 'completed' ? 'green' : p.status === 'in_progress' ? 'amber' : 'muted'}>{p.status}</Badge>{p.kind === 'preparation' && <Badge tone="muted">{p.kind}</Badge>}</div>
                    <div className="mt-0.5 text-[11px] leading-relaxed text-ink-300">{p.description}</div>
                  </div>
                  <span className="font-mono text-[10px] text-ink-500">{(plan.steps || []).filter((s: any) => s.phase_id === p.id && s.action).length} steps</span>
                </div>
              ))}
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <Field label="Safety considerations"><ListBlock items={plan.safety_considerations} /></Field>
            <Field label="Design uncertainties"><div className="rounded-lg border border-warn/25 bg-warn/5 p-2.5"><ListBlock items={plan.uncertainties} /></div></Field>
          </div>

          {(plan.visual_details?.length > 0 || plan.inferred_details?.length > 0 || plan.reference_summary?.length > 0) && (
            <div>
              <div className="label mb-1.5">Reference image analysis</div>
              <div className="space-y-1.5 text-[11px] leading-relaxed">
                {(plan.visual_details || []).map((d: any, i: number) => <div key={`v${i}`} className="rounded border border-signal/20 bg-signal/5 px-2.5 py-1.5"><Badge tone="green">visible</Badge> <span className="text-ink-200">{d.filename ? `${d.filename}: ` : ''}{d.text || d.description || JSON.stringify(d)}</span></div>)}
                {(plan.inferred_details || []).map((d: any, i: number) => <div key={`i${i}`} className="rounded border border-warn/20 bg-warn/5 px-2.5 py-1.5"><Badge tone="amber">inferred</Badge> <span className="text-ink-200">{d.filename ? `${d.filename}: ` : ''}{d.text || d.description || JSON.stringify(d)}</span></div>)}
                {(plan.reference_summary || []).map((d: any, i: number) => <div key={`r${i}`} className="text-ink-300">• {d.filename || 'Reference'}: {d.text || d.description || JSON.stringify(d)}</div>)}
              </div>
            </div>
          )}

          {plan.revisions?.length > 0 && (
            <div>
              <div className="label mb-1.5">Revision history</div>
              <div className="space-y-1.5">
                {plan.revisions.map((r: any, i: number) => (
                  <div key={r.id || i} className="rounded-lg border border-ink-700 bg-ink-900/50 px-3 py-2 text-[11px] text-ink-200">
                    <div className="flex items-center gap-1.5"><Badge tone="muted">v{r.version ?? '?'}</Badge><span className="text-ink-400">{formatDateTime(r.created_at || r.ts)} · {r.source || r.provider_label || 'revision'}</span></div>
                    {r.instruction && <div className="mt-1 text-ink-100">“{r.instruction}”</div>}
                    <ul className="mt-1 list-disc space-y-0.5 pl-4">{((r.summary && Array.isArray(r.summary)) ? r.summary : [r.summary]).filter(Boolean).map((s: string, j: number) => <li key={j}>{s}</li>)}</ul>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === 'revise' && (
        <div className="space-y-4">
          <div className="rounded-lg border border-ink-700 bg-ink-900/50 p-3 text-xs leading-relaxed text-ink-300">
            Ask for a revision in plain language. Revisions create a new plan version, recalculate Survival materials, expire pending approvals and reset approval to draft. With a connected model provider the instruction is interpreted by the model; Mock mode uses local rules. Examples:
            <div className="mt-2 flex flex-wrap gap-1.5">
              {['Make the roof taller', 'Add red accents', 'Add more windows', 'Add lanterns for better lighting', 'Make it cheaper in Survival mode', 'Add glass'].map((ex) => (
                <button key={ex} className="rounded-full border border-ink-600 bg-ink-850 px-2.5 py-1 text-[11px] text-ink-200 hover:border-mcb-500/60 hover:text-white" onClick={() => setInstruction(ex)}>{ex}</button>
              ))}
            </div>
          </div>
          <div>
            <label className="label mb-1 block" htmlFor="plan-revise-instruction">Revision instruction</label>
            <textarea id="plan-revise-instruction" className="textarea min-h-[110px]" placeholder="Describe what to change in the plan…" value={instruction} onChange={(e) => setInstruction(e.target.value)} maxLength={1000} disabled={locked} />
            <div className="mt-1 text-right font-mono text-[10px] text-ink-500">{instruction.length} / 1000</div>
          </div>
          <button className="btn btn-primary" onClick={revise} disabled={locked || instruction.trim().length < 2}>
            {busy === 'revise-plan' ? <Spinner /> : <Wand2 size={14} />} {busy === 'revise-plan' ? 'Revising plan…' : 'Revise plan (creates draft)'}
          </button>
        </div>
      )}

      {tab === 'edit' && (
        <div className="space-y-4">
          <div className="rounded-lg border border-warn/30 bg-warn/5 p-3 text-xs leading-relaxed text-amber-100">
            Manual edits save as a new draft version and reset approval. Changing footprint, height or palette rebuilds steps and estimated materials. Existing progress statuses reset. You cannot change the game mode here.
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="label mb-1 block" htmlFor="edit-title">Plan title</label>
              <input id="edit-title" className="input" value={form.title || ''} onChange={(e) => setForm((f: any) => ({ ...f, title: e.target.value }))} maxLength={120} disabled={locked} />
            </div>
            <div>
              <label className="label mb-1 block" htmlFor="edit-style">Style (used by revisions)</label>
              <input id="edit-style" className="input" value={form.style || ''} onChange={(e) => setForm((f: any) => ({ ...f, style: e.target.value }))} maxLength={120} disabled={locked} />
            </div>
            <div>
              <label className="label mb-1 block" htmlFor="edit-w">Footprint width (3–41)</label>
              <input id="edit-w" type="number" min={3} max={41} className="input" value={form.footprint_w ?? ''} onChange={(e) => setForm((f: any) => ({ ...f, footprint_w: e.target.value }))} disabled={locked} />
            </div>
            <div>
              <label className="label mb-1 block" htmlFor="edit-d">Footprint depth (3–41)</label>
              <input id="edit-d" type="number" min={3} max={41} className="input" value={form.footprint_d ?? ''} onChange={(e) => setForm((f: any) => ({ ...f, footprint_d: e.target.value }))} disabled={locked} />
            </div>
            <div>
              <label className="label mb-1 block" htmlFor="edit-h">Height (3–40)</label>
              <input id="edit-h" type="number" min={3} max={40} className="input" value={form.height ?? ''} onChange={(e) => setForm((f: any) => ({ ...f, height: e.target.value }))} disabled={locked} />
            </div>
            <div>
              <label className="label mb-1 block" htmlFor="edit-palette">Palette names (comma separated, max 9)</label>
              <input id="edit-palette" className="input" value={form.palette_names || ''} onChange={(e) => setForm((f: any) => ({ ...f, palette_names: e.target.value }))} placeholder="Stone Bricks, Dark Oak Planks, …" disabled={locked} />
            </div>
          </div>
          <div>
            <label className="label mb-1 block" htmlFor="edit-interp">Design interpretation</label>
            <textarea id="edit-interp" className="textarea min-h-[120px]" value={form.interpretation || ''} onChange={(e) => setForm((f: any) => ({ ...f, interpretation: e.target.value }))} maxLength={4000} disabled={locked} />
          </div>
          <div>
            <label className="label mb-1 block" htmlFor="edit-notes">Edit note (optional, added to revision history)</label>
            <input id="edit-notes" className="input" value={form.notes || ''} onChange={(e) => setForm((f: any) => ({ ...f, notes: e.target.value }))} maxLength={2000} disabled={locked} />
          </div>
          <button className="btn btn-primary" onClick={saveEdits} disabled={locked}><Save size={14} /> {busy === 'patch-plan' ? 'Saving…' : 'Save manual edits (resets approval)'}</button>
        </div>
      )}
    </Modal>
  );
}

export function RecoveryModal({ open, recovery, busy, setBusy, onClose, onRefreshAll, onError, onToast }: any) {
  const job = recovery?.job;
  const cp = recovery?.checkpoint;
  const jobId = job?.id;
  const [preview, setPreview] = useState<any | null>(null);
  const [previewError, setPreviewError] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [note, setNote] = useState('');
  const [localError, setLocalError] = useState('');
  const [checkpointShot, setCheckpointShot] = useState<any | null>(recovery?.checkpoint_screenshot || null);

  useEffect(() => {
    if (open) {
      setPreview(recovery?.fresh_screenshot ? recovery : null);
      setPreviewError('');
      setConfirm(false);
      setNote('');
      setLocalError('');
      setCheckpointShot(recovery?.checkpoint_screenshot || null);
    }
  }, [open, jobId]);

  if (!job || !cp) return null;
  const summary: string[] = preview?.summary || recovery?.summary || [];
  const unresolved: string[] = preview?.unresolved || recovery?.unresolved || [];
  const fresh = preview?.fresh_screenshot || null;
  const cpShotId = cp.screenshot_id || checkpointShot?.id;
  const changed = preview?.changed;
  const diff = preview?.visual_difference_score;
  const captureError = preview?.capture_error;

  const capturePreview = async () => {
    setPreviewError('');
    setLocalError('');
    setBusy?.('recovery-preview');
    try {
      const res = await post(`/jobs/${jobId}/recovery/preview`, {}, { timeoutMs: 0 });
      setPreview(res);
      await onRefreshAll();
    } catch (err: any) {
      setPreviewError(err?.message || 'Could not capture a fresh preview.');
    } finally {
      setBusy?.(null);
    }
  };

  const recover = async () => {
    if (!confirm) {
      setLocalError('Confirm that the fresh screenshot shows the correct world and worksite first.');
      return;
    }
    setLocalError('');
    setBusy?.('recover');
    try {
      await post(`/jobs/${jobId}/recover`, { confirm_world: true, note: note.trim() }, { timeoutMs: 0 });
      onToast?.('Job recovered as PAUSED using the verified checkpoint. Nothing resumed automatically. Use Resume in the control rail after you are ready.');
      await onRefreshAll();
      onClose();
    } catch (err: any) {
      setLocalError(err?.message || 'Recovery failed.');
    } finally {
      setBusy?.(null);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      wide
      kicker="Checkpoint recovery"
      title={`Recover job ${jobId}`}
      subtitle="Nothing resumes automatically after a restart, crash, disconnect or emergency stop. Capture a fresh screenshot, verify the world, then confirm."
      footer={
        <>
          <div className="mr-auto text-[11px] text-ink-400">Recovery only restores the last verified checkpoint as a paused job. Resume is a separate step.</div>
          <button className="btn" onClick={onClose}>Close</button>
          <button className="btn btn-primary" onClick={recover} disabled={!confirm || !fresh || unresolved.length > 0 || busy === 'recover'}>
            {busy === 'recover' ? <Spinner /> : <RotateCcw size={14} />} Recover job (stays paused)
          </button>
        </>
      }
    >
      <div className="space-y-4">
        {summary.length > 0 && (
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-3">
            <div className="label mb-1.5">Recovery summary</div>
            <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink-100">{summary.map((s, i) => <li key={i}>{s}</li>)}</ul>
          </div>
        )}
        {unresolved.length > 0 && (
          <ErrorBanner tone="error" message={`Recovery is blocked: ${unresolved.join(' ')}`} />
        )}
        {previewError && <ErrorBanner message={previewError} onDismiss={() => setPreviewError('')} />}
        {captureError && <ErrorBanner tone="warn" message={`Fresh capture failed: ${captureError}`} />}
        {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}

        <div className="grid gap-3 md:grid-cols-2">
          <div className="rounded-xl border border-ink-700 bg-ink-900/50 p-2.5">
            <div className="mb-2 flex items-center justify-between"><span className="label">Checkpoint screenshot</span><span className="font-mono text-[10px] text-ink-500">{formatTime(cp.timestamp)}</span></div>
            {cpShotId ? (
              <img src={screenshotUrl(cpShotId)} alt="Checkpoint screenshot" className={`aspect-video w-full rounded-lg border border-ink-700 object-contain ${recovery?.checkpoint_screenshot?.simulated || detailSimulated(cp) ? '' : ''}`} />
            ) : (
              <div className="flex aspect-video items-center justify-center rounded-lg border border-dashed border-ink-700 text-xs text-ink-500">No checkpoint screenshot stored</div>
            )}
            <div className="mt-2 space-y-0.5">
              <KV k="Last verified action"><span className="text-ink-100">{cp.last_verified_action || 'None'}</span></KV>
              <KV k="Phase"><span className="font-mono text-[10px]">{cp.phase_id || '—'}</span></KV>
              <KV k="Completed / remaining steps"><span className="font-mono">{cp.completed_step_ids?.length || 0} / {cp.remaining_step_ids?.length || 0}</span></KV>
              <KV k="Hotbar observation"><span className="text-ink-300">{cp.observations?.hotbar ? JSON.stringify(cp.observations.hotbar).slice(0, 100) : 'Unknown'}</span></KV>
              <KV k="Inventory observation"><span className="text-ink-300">{cp.observations?.inventory ? JSON.stringify(cp.observations.inventory).slice(0, 100) : 'Unknown'}</span></KV>
              <KV k="Health / hunger"><span className="text-ink-300">{obsText(cp.observations?.health)} / {obsText(cp.observations?.hunger)}</span></KV>
              <KV k="Safety state"><span className="font-mono text-[10px]">{cp.safety_state || 'unknown'}</span></KV>
              <KV k="Pending approvals in checkpoint"><span className="font-mono">{cp.pending_approvals?.length || 0}</span></KV>
            </div>
          </div>
          <div className="rounded-xl border border-ink-700 bg-ink-900/50 p-2.5">
            <div className="mb-2 flex items-center justify-between">
              <span className="label">Fresh screenshot</span>
              <button className="btn btn-sm" onClick={capturePreview} disabled={busy === 'recovery-preview'}>
                {busy === 'recovery-preview' ? <Spinner /> : <Camera size={13} />} {busy === 'recovery-preview' ? 'Waiting for Minecraft focus…' : fresh ? 'Recapture fresh view' : 'Capture fresh preview'}
              </button>
            </div>
            {fresh ? (
              <>
                <img src={screenshotUrl(fresh.id)} alt="Fresh recovery screenshot" className="aspect-video w-full rounded-lg border border-ink-700 object-contain" />
                <div className="mt-2 space-y-0.5">
                  <KV k="Captured"><span>{formatTime(fresh.created_at)}</span></KV>
                  <KV k="Backend">{fresh.simulated ? <Badge tone="amber">Simulated — not real Minecraft</Badge> : <Badge tone="green">Real screen capture</Badge>}</KV>
                  <KV k="Visual difference score">{diff !== null && diff !== undefined ? <span className="font-mono">{Number(diff).toFixed(4)}</span> : 'Unknown'}</KV>
                  <KV k="Comparison">{changed === true ? <span className="text-warn">The view differs from the checkpoint screenshot. Check the world carefully.</span> : changed === false ? <span className="text-signal">No large visual difference detected from the checkpoint image (not a block-level proof).</span> : '—'}</KV>
                </div>
              </>
            ) : (
              <div className="flex aspect-video flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-ink-700 px-4 text-center">
                <ImageIcon size={26} className="text-ink-500" />
                <div className="text-xs text-ink-300">No fresh screenshot yet. Click “Capture fresh preview” and switch to Minecraft within 20 seconds if prompted. No input is sent for a recovery capture.</div>
              </div>
            )}
          </div>
        </div>

        <div className="rounded-lg border border-ink-700 bg-ink-900/50 p-3">
          <label className="flex cursor-pointer items-start gap-2 text-xs leading-relaxed text-ink-100">
            <input type="checkbox" className="mt-0.5 accent-mcb-500" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} disabled={!fresh || unresolved.length > 0} />
            <span>I have compared the fresh screenshot with the checkpoint and confirm this is the correct world and worksite, with the build in a state I recognize. I understand recovery restores the last verified checkpoint only and does not resume the job.</span>
          </label>
          <label className="label mb-1 mt-3 block" htmlFor="recovery-note">Recovery note (optional)</label>
          <input id="recovery-note" className="input py-1.5 text-xs" placeholder="For example: world matched, roof half built" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
        </div>
      </div>
    </Modal>
  );
}

function detailSimulated(cp: any) {
  return false;
}

export function CalibrationModal({ open, detail, controller, app, onClose, onRefreshAll, onToast }: any) {
  const [activePoint, setActivePoint] = useState<'creative_search' | 'creative_first_result'>('creative_search');
  const [localError, setLocalError] = useState('');
  const [saving, setSaving] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [windows, setWindows] = useState<any[]>([]);
  const [targetId, setTargetId] = useState('');
  const [loadingWindows, setLoadingWindows] = useState(false);
  const [targetError, setTargetError] = useState('');
  const imgRef = useRef<HTMLImageElement | null>(null);
  const shot = detail?.screenshots?.[0] || null;
  const project = detail?.project;
  const cal = controller?.calibration || {};

  const loadWindows = async () => {
    setLoadingWindows(true);
    setTargetError('');
    try {
      const res: any = await get('/controller/capture-windows');
      const list = res?.windows || [];
      setWindows(list);
      const savedId = res?.selected?.window_id;
      const saved = savedId !== undefined && savedId !== null ? String(savedId) : '';
      const preferred = saved && list.some((w: any) => String(w.window_id) === saved)
        ? saved
        : String((list.find((w: any) => /minecraft|blockintosh|wine/i.test(`${w.app || ''} ${w.title || ''}`)) || list[0])?.window_id ?? '');
      setTargetId((old) => (old && list.some((w: any) => String(w.window_id) === old) ? old : preferred));
    } catch (err: any) {
      setTargetError(err?.message || 'Could not list open windows.');
    } finally {
      setLoadingWindows(false);
    }
  };

  useEffect(() => {
    if (open) void loadWindows();
  }, [open]);

  const chooseTarget = async (value: string) => {
    setTargetId(value);
    setTargetError('');
    setSaving(true);
    try {
      await put('/settings/capture-target', { window_id: value ? Number(value) : null });
      await onRefreshAll();
    } catch (err: any) {
      setTargetError(err?.message || 'Could not select the capture window.');
    } finally {
      setSaving(false);
    }
  };

  const clickImage = async (e: React.MouseEvent<HTMLDivElement>) => {
    if (!imgRef.current) return;
    const rect = imgRef.current.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width;
    const y = (e.clientY - rect.top) / rect.height;
    if (x < 0 || y < 0 || x > 1 || y > 1) return;
    setLocalError('');
    setSaving(true);
    try {
      await put('/settings/calibration', { name: activePoint, x: Math.round(x * 10000) / 10000, y: Math.round(y * 10000) / 10000 });
      onToast?.(`${activePoint === 'creative_search' ? 'Search box' : 'First result'} calibrated at (${x.toFixed(3)}, ${y.toFixed(3)}).`);
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Could not save calibration.');
    } finally {
      setSaving(false);
    }
  };

  const clearPoint = async (name: string) => {
    setSaving(true);
    try {
      await del(`/settings/calibration/${name}`);
      onToast?.(`Calibration point cleared: ${name}.`);
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Could not clear calibration.');
    } finally {
      setSaving(false);
    }
  };

  const useDemo = async () => {
    setSaving(true);
    try {
      await put('/settings/calibration', { name: 'creative_search', x: 0.42, y: 0.16 });
      await put('/settings/calibration', { name: 'creative_first_result', x: 0.2, y: 0.32 });
      onToast?.('Simulated backend calibration points saved. These only match the simulated Creative inventory.');
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Could not save demo calibration.');
    } finally {
      setSaving(false);
    }
  };

  const capture = async () => {
    if (!project) return;
    setCapturing(true);
    setLocalError('');
    try {
      const payload: any = { project_id: project.id };
      if (targetId) payload.window_id = Number(targetId);
      await post('/controller/screenshot', payload, { timeoutMs: 0 });
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Screenshot capture failed.');
    } finally {
      setCapturing(false);
    }
  };

  if (!open) return null;
  return (
    <Modal open={open} onClose={onClose} wide kicker="Creative inventory calibration" title="Mark the two inventory points"
      subtitle="Calibration is required before Creative block selection can run. Coordinates are stored as fractions of the screenshot, so redo this if the window size, resolution or GUI scale changes."
      footer={<><div className="mr-auto text-[11px] text-ink-400">No input is sent while calibrating. Both points are required for Start in Creative mode.</div><button className="btn" onClick={onClose}>Done</button></>}
    >
      <div className="space-y-3">
        <div className="flex flex-wrap gap-1.5">
          <button className={`btn btn-sm ${activePoint === 'creative_search' ? 'btn-primary' : ''}`} onClick={() => setActivePoint('creative_search')}><Crosshair size={13} /> 1. Creative search box</button>
          <button className={`btn btn-sm ${activePoint === 'creative_first_result' ? 'btn-primary' : ''}`} onClick={() => setActivePoint('creative_first_result')}><Crosshair size={13} /> 2. First search result</button>
          {app?.simulated && <button className="btn btn-sm btn-signal" onClick={useDemo} disabled={saving}>Use simulated demo points</button>}
        </div>
        <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-2.5">
          <label htmlFor="capture-window" className="label mb-1 block">Capture window / program</label>
          <div className="flex flex-wrap items-center gap-1.5">
            <select id="capture-window" className="select min-w-[240px] flex-1 text-xs" value={targetId} onChange={(e) => void chooseTarget(e.target.value)} disabled={saving || loadingWindows}>
              <option value="">Full screen — wait for Minecraft focus</option>
              {windows.map((w: any) => <option key={w.window_id} value={String(w.window_id)}>{w.app}{w.title ? ` — ${w.title}` : ''} · {w.width}×{w.height}</option>)}
            </select>
            <button type="button" className="btn btn-sm" onClick={() => void loadWindows()} disabled={loadingWindows || saving}><RefreshCw size={12} /> Refresh list</button>
          </div>
          <div className="mt-1 text-[10px] leading-relaxed text-ink-400">
            {targetId ? 'Captures this window directly. It does not need Minecraft focus. Calibration clicks map to this window.' : 'No window selected. Capture waits up to 20 seconds for Minecraft focus.'}
          </div>
          {targetError && <div className="mt-1.5"><ErrorBanner message={targetError} onDismiss={() => setTargetError('')} /></div>}
        </div>
        <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-2.5 text-[11px] leading-relaxed text-ink-300">
          Open Minecraft in Creative mode and press <kbd className="rounded bg-ink-700 px-1">E</kbd> to show the Creative inventory, then capture a screenshot. Select “1. Creative search box” and click the search field in the image below. Then select “2. First search result” and click the first item that appears when searching. The controller uses these two clicks plus allowlisted search text and the slot number key. It verifies a visible hotbar change afterwards.
        </div>
        {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
        {!shot ? (
          <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-ink-700 px-4 py-10 text-center">
            <Camera size={26} className="text-ink-500" />
            <div className="text-sm font-medium text-ink-100">No screenshot to calibrate on</div>
            <div className="max-w-md text-xs leading-relaxed text-ink-300">Capture a screenshot first. Select a window above to capture it directly, or choose full screen and switch to Minecraft within 20 seconds. No input is sent during capture.</div>
            <button className="btn btn-primary btn-sm mt-1" onClick={capture} disabled={capturing}>{capturing ? <Spinner /> : <Camera size={13} />} {capturing ? (targetId ? 'Capturing window…' : 'Waiting for Minecraft focus…') : (targetId ? 'Capture selected window' : 'Capture screenshot')}</button>
          </div>
        ) : (
          <div className="overflow-auto rounded-xl border border-ink-700 bg-black/60 p-2">
            <div className="relative mx-auto inline-block max-w-full cursor-crosshair select-none" onClick={clickImage} role="button" tabIndex={0} aria-label="Screenshot for calibration: click to place the selected point">
              <img ref={imgRef} src={screenshotUrl(shot.id)} alt="Screenshot used for calibration" className="block h-auto max-h-[58vh] w-auto max-w-full" draggable={false} />
              {(['creative_search', 'creative_first_result'] as const).map((name) => {
                const pt = cal[name];
                if (!pt) return null;
                const isActive = activePoint === name;
                return (
                  <div key={name} className="pointer-events-none absolute" style={{ left: `${pt.x * 100}%`, top: `${pt.y * 100}%`, transform: 'translate(-50%, -50%)' }}>
                    <div className={`h-6 w-6 rounded-full border-2 ${isActive ? 'border-mcb-400 bg-mcb-500/30 shadow-glow' : 'border-signal bg-signal/20'}`} />
                    <div className="absolute left-1/2 top-7 -translate-x-1/2 whitespace-nowrap rounded bg-black/90 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider text-white">{name === 'creative_search' ? 'search box' : 'first result'} · {pt.x.toFixed(3)}, {pt.y.toFixed(3)}</div>
                  </div>
                );
              })}
              {saving && <div className="absolute inset-0 flex items-center justify-center bg-black/30"><Spinner size={22} /></div>}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-1.5 px-1">
              <Badge tone={shot.simulated ? 'amber' : 'muted'}>{shot.simulated ? 'Simulated screenshot — points only match the demo backend' : 'Real screen capture'}</Badge>
              <span className="font-mono text-[10px] text-ink-500">{shot.width}×{shot.height} · {formatDateTime(shot.created_at)}</span>
              <button className="btn btn-sm ml-auto" onClick={capture} disabled={capturing}>{capturing ? <Spinner /> : <RefreshCw size={12} />} {capturing ? (targetId ? 'Capturing window…' : 'Waiting for focus…') : (targetId ? 'Recapture selected window' : 'Recapture')}</button>
            </div>
          </div>
        )}
        <div className="grid gap-2 sm:grid-cols-2">
          {(['creative_search', 'creative_first_result'] as const).map((name) => (
            <div key={name} className="flex items-center justify-between gap-2 rounded-lg border border-ink-700 bg-ink-900/50 px-3 py-2">
              <div>
                <div className="text-xs font-medium text-white">{name === 'creative_search' ? 'Creative search box' : 'First search result'}</div>
                <div className="font-mono text-[10px] text-ink-400">{cal[name] ? `(${cal[name].x.toFixed(4)}, ${cal[name].y.toFixed(4)})` : 'Not calibrated'}</div>
              </div>
              {cal[name] ? <button className="btn btn-sm btn-ghost" onClick={() => clearPoint(name)} disabled={saving}><Trash2 size={12} /> Clear</button> : <Badge tone="amber">Required</Badge>}
            </div>
          ))}
        </div>
      </div>
    </Modal>
  );
}

export function ScreenshotModal({ shot, onClose }: { shot: any | null; onClose: () => void }) {
  if (!shot) return null;
  return (
    <Modal open={!!shot} onClose={onClose} wide kicker="Screenshot record" title={`${shot.label || 'Screenshot'} · ${shot.simulated ? 'Simulated' : 'Real capture'}`} subtitle={`${formatDateTime(shot.created_at)} · ${shot.width}×${shot.height} · project ${shot.project_id || '—'} · job ${shot.job_id || '—'}`}>
      <img src={screenshotUrl(shot.id)} alt={shot.label || 'Screenshot'} className="mx-auto max-h-[68vh] w-auto rounded-lg border border-ink-700 object-contain" />
      {shot.simulated && <div className="mt-3"><ErrorBanner tone="warn" message="This image was produced by the simulated backend for tests and UI demos. It is not real Minecraft footage and no OS input was sent." /></div>}
    </Modal>
  );
}
