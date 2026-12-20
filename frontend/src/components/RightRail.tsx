import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  CircleStop,
  Crosshair,
  Eye,
  Gauge,
  Hand,
  MoveUp,
  Pause,
  Pencil,
  Play,
  RotateCcw,
  Shield,
  ShieldAlert,
  Square,
  X,
} from 'lucide-react';
import { del, formatDateTime, formatTime, patch, post, put, relativeTime } from '../api';
import { Badge, ErrorBanner, KV, Panel, RiskBadge, Spinner, StateBadge, StatusDot } from '../ui';

function ApprovalCard({ ap, controller, detail, onRefreshAll, onOpenPlan, onPause, onError, onToast, busy, setBusy }: any) {
  const [attest, setAttest] = useState(false);
  const [note, setNote] = useState('');
  const [localError, setLocalError] = useState('');
  const [expanded, setExpanded] = useState(true);
  const active = controller?.pending_approval?.id === ap.id && controller?.state === 'waiting_approval';
  const alreadyDecided = ap.status && ap.status !== 'pending';
  const needsAttestation = !!ap.attestation_required;
  const canApprove = !needsAttestation || attest;

  const decide = async (approved: boolean) => {
    setLocalError('');
    if (approved && !canApprove) {
      setLocalError('Confirm the attestation statement before approving.');
      return;
    }
    setBusy?.(`approval-${ap.id}`);
    try {
      await post(`/approvals/${ap.id}/${approved ? 'approve' : 'reject'}`, { attestation_confirmed: approved ? attest : false, note }, { timeoutMs: 30000 });
      onToast?.(
        approved
          ? 'Approval recorded for this specific action only. If a job is running, switch to and keep Minecraft focused: the controller waits for game focus before sending any input.'
          : 'Action rejected. The job was paused safely.',
      );
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Decision failed.');
      await onRefreshAll();
    } finally {
      setBusy?.(null);
    }
  };

  const kindLabels: Record<string, string> = {
    worksite: 'Worksite',
    action: 'Action',
    aim: 'Guided aim',
    view_change: 'View change',
    gathering: 'Gathering',
    substitution: 'Substitution',
  };

  if (alreadyDecided) return null;

  return (
    <article className={`rounded-xl border ${active ? 'border-mcb-500/60 bg-mcb-500/[0.06] shadow-glow' : 'border-warn/30 bg-ink-900/70'}`}>
      <button className="flex w-full items-start gap-2 px-3 py-2.5 text-left" onClick={() => setExpanded((v) => !v)}>
        <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${active ? 'animate-blink bg-mcb-400' : 'bg-warn'}`} />
        <span className="min-w-0 flex-1">
          <span className="kicker block">{kindLabels[ap.kind] || ap.kind} approval {active ? '· waiting now' : '· pending'}</span>
          <span className="mt-0.5 block text-sm font-semibold leading-snug text-white">{ap.title}</span>
        </span>
        {expanded ? <ChevronUp size={15} className="mt-1 shrink-0 text-ink-400" /> : <ChevronDown size={15} className="mt-1 shrink-0 text-ink-400" />}
      </button>
      {expanded && (
        <div className="space-y-2.5 border-t border-ink-700/60 px-3 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <RiskBadge level={ap.risk_level} />
            <Badge tone={ap.changes_design ? 'amber' : 'muted'}>{ap.changes_design ? 'changes design' : 'no design change'}</Badge>
            <Badge tone="muted">{ap.reversibility}</Badge>
          </div>
          <div className="space-y-2 text-[11px] leading-relaxed">
            <div><div className="label mb-0.5">Proposed action</div><div className="whitespace-pre-line text-ink-100">{ap.proposed_action}</div></div>
            <div><div className="label mb-0.5">Reason</div><div className="text-ink-200">{ap.reason}</div></div>
            <div><div className="label mb-0.5">Expected outcome</div><div className="text-ink-200">{ap.expected_outcome}</div></div>
            <div className="grid grid-cols-2 gap-2">
              <div><div className="label mb-0.5">Location</div><div className="whitespace-pre-line text-ink-200">{ap.location || 'Unknown'}</div></div>
              <div><div className="label mb-0.5">Scope</div><div className="text-ink-200">{ap.scope || 'One bounded action'}</div></div>
            </div>
            <div><div className="label mb-0.5">Risk / reversibility</div><div className="text-ink-200">{ap.risk_level} risk · {ap.reversibility}</div></div>
            {ap.attestation_required && (
              <div className="rounded-lg border border-warn/40 bg-warn/10 p-2.5 text-amber-50">
                <div className="label mb-1 text-warn">Attestation required</div>
                <div className="mb-2 text-[11px] leading-relaxed">{ap.attestation_required}</div>
                <label className="flex cursor-pointer items-start gap-2 text-[11px] font-medium">
                  <input type="checkbox" className="mt-0.5 accent-mcb-500" checked={attest} onChange={(e) => setAttest(e.target.checked)} />
                  <span>I have read this and confirm it is true in my game right now.</span>
                </label>
              </div>
            )}
            <div>
              <label className="label mb-1 block" htmlFor={`note-${ap.id}`}>Note (optional)</label>
              <input id={`note-${ap.id}`} className="input py-1.5 text-xs" placeholder="Optional note stored with this decision" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
            </div>
            {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
            <div className="flex flex-wrap gap-1.5 pt-1">
              <button className="btn btn-sm btn-primary" onClick={() => decide(true)} disabled={!canApprove || busy === `approval-${ap.id}` || !!detail?.active_job && ap.kind === 'gathering' && !active} title={!canApprove ? 'Confirm the attestation first' : 'Approve only this described action'}>
                {busy === `approval-${ap.id}` ? <Spinner /> : <Check size={13} />} Approve
              </button>
              <button className="btn btn-sm" onClick={() => decide(false)} disabled={busy === `approval-${ap.id}`}><X size={13} /> Reject</button>
              <button className="btn btn-sm btn-ghost" onClick={onOpenPlan}><Pencil size={12} /> Edit Plan</button>
              {active && <button className="btn btn-sm btn-ghost" onClick={onPause}><Pause size={12} /> Pause</button>}
            </div>
            {active && ap.kind !== 'gathering' && (
              <div className="rounded-md border border-ink-700 bg-ink-900 px-2.5 py-2 text-[10px] leading-relaxed text-ink-300">
                Approve applies only to this described action or bounded iteration. After approving, switch to Minecraft and keep it in front within 20 seconds; no input is sent while another app has focus.
              </div>
            )}
          </div>
        </div>
      )}
    </article>
  );
}

function AutoBuildPanel({ controller, onRefreshAll, onToast }: any) {
  const saved = controller?.auto_build || {};
  const [enabled, setEnabled] = useState(false);
  const [form, setForm] = useState({ x: 0, y: 0, z: 0, yaw: 0, pitch: 0, degrees_per_pixel: 0.15 });
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (loaded || saved.enabled === undefined) return;
    setEnabled(!!saved.enabled);
    setForm({
      x: Number(saved.x ?? 0),
      y: Number(saved.y ?? 0),
      z: Number(saved.z ?? 0),
      yaw: Number(saved.yaw ?? 0),
      pitch: Number(saved.pitch ?? 0),
      degrees_per_pixel: Number(saved.degrees_per_pixel ?? 0.15),
    });
    setLoaded(true);
  }, [saved, loaded]);

  const setField = (key: string, value: string) => {
    const n = Number(value);
    setForm((old) => ({ ...old, [key]: Number.isFinite(n) ? n : 0 }));
  };

  const save = async () => {
    setErr('');
    setBusy(true);
    try {
      await put('/settings/auto-build', { enabled, ...form });
      onToast?.(enabled ? 'Auto-build saved. Enter your current player pose before you start or resume.' : 'Auto-build turned off.');
      await onRefreshAll();
    } catch (e: any) {
      setErr(e?.message || 'Could not save auto-build settings.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel kicker="Auto-build (experimental)" title="Move player & place all blocks" icon={<MoveUp size={15} className="text-mcb-400" />} bodyClass="space-y-2.5 p-3">
      <label className="flex cursor-pointer items-start gap-2 text-xs leading-relaxed text-ink-100">
        <input type="checkbox" className="mt-0.5 accent-mcb-500" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        <span>Auto-build: walk my character along the footprint edge and place every planned block. One approval covers the run.</span>
      </label>
      <button className="btn btn-sm w-full" onClick={() => setOpen((v) => !v)}>
        {open ? 'Hide' : 'Show'} start pose {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
      </button>
      {open && (
        <div className="space-y-2">
          <div className="grid grid-cols-3 gap-1.5">
            {(['x', 'y', 'z'] as const).map((k) => (
              <label key={k} className="block">
                <span className="label mb-1 block">{k.toUpperCase()} (feet)</span>
                <input type="number" step="0.5" className="input py-1.5 text-xs" value={form[k]} onChange={(e) => setField(k, e.target.value)} />
              </label>
            ))}
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            <label className="block">
              <span className="label mb-1 block">Yaw °</span>
              <input type="number" step="15" className="input py-1.5 text-xs" value={form.yaw} onChange={(e) => setField('yaw', e.target.value)} />
            </label>
            <label className="block">
              <span className="label mb-1 block">Pitch °</span>
              <input type="number" step="5" className="input py-1.5 text-xs" value={form.pitch} onChange={(e) => setField('pitch', e.target.value)} />
            </label>
            <label className="block">
              <span className="label mb-1 block">Mouse °/px</span>
              <input type="number" step="0.01" className="input py-1.5 text-xs" value={form.degrees_per_pixel} onChange={(e) => setField('degrees_per_pixel', e.target.value)} />
            </label>
          </div>
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-2.5 py-2 text-[11px] leading-relaxed text-ink-300">
            Stand on flat ground one block outside the build footprint, facing the build. Read X, Y, Z from Minecraft (turn on Show Coordinates in world settings). Y is your feet level. Yaw: 0 = south (+Z), 90 = west (−X), −90 = east (+X), 180 = north (−Z). Mouse scale: 0.15 at default sensitivity. The app estimates your position from its own moves, so check the first blocks. Pause and update the pose if you move the character yourself.
          </div>
        </div>
      )}
      {err && <ErrorBanner message={err} onDismiss={() => setErr('')} />}
      <button className="btn btn-sm w-full" onClick={save} disabled={busy}>
        {busy ? <Spinner /> : <Check size={13} />} Save auto-build
      </button>
    </Panel>
  );
}

export function RightRail({
  detail,
  controller,
  provider,
  app,
  busy,
  setBusy,
  onRefreshAll,
  onOpenPlan,
  onOpenRecovery,
  onOpenCalibration,
  onError,
  onToast,
}: any) {
  const [moveMs, setMoveMs] = useState(500);
  const [localError, setLocalError] = useState('');
  const [confirmResume, setConfirmResume] = useState<any | null>(null);
  const [manualBusy, setManualBusy] = useState('');
  const project = detail?.project;
  const plan = detail?.plan;
  const state = controller?.state || 'idle';
  const jobId = controller?.job_id;
  const canStart = detail?.can_start || { allowed: false, reasons: ['No project selected.'] };
  const mode = project?.mode || plan?.mode || 'creative';
  const pendingApprovals = (detail?.pending_approvals || []).filter((a: any) => a.status === 'pending');
  const activeJob = detail?.active_job;

  const control = async (label: string, fn: () => Promise<any>, okMessage?: string) => {
    setLocalError('');
    setBusy?.(label);
    try {
      await fn();
      if (okMessage) onToast?.(okMessage);
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Action failed.');
      await onRefreshAll();
    } finally {
      setBusy?.(null);
    }
  };

  const startJob = () =>
    control(
      'start',
      () => post(`/projects/${project.id}/jobs`, {}, { timeoutMs: 30000 }),
      'Job started. It will first ask for Minecraft focus and a worksite confirmation; no input is sent until you approve.',
    );

  const pauseJob = async () => {
    if (state === 'running' || state === 'waiting_approval') {
      await control('pause', () => post('/controller/pause', {}), 'Paused. Queued actions were cancelled, held inputs released, and a checkpoint saved.');
    }
  };

  const resumeJob = async (confirm = false) => {
    setLocalError('');
    setBusy?.('resume');
    try {
      await post(`/jobs/${jobId}/resume`, { confirm, note: confirm ? 'Environment change confirmed by user' : '' }, { timeoutMs: 30000 });
      setConfirmResume(null);
      onToast?.('Resume requested. The controller rechecks focus and screen first; follow any focus prompt.');
      await onRefreshAll();
    } catch (err: any) {
      if (err?.code === 'confirmation_required') {
        const reasons = err?.data?.reasons || [err.message];
        setConfirmResume({ message: err.message, reasons });
      } else {
        setLocalError(err?.message || 'Resume failed.');
      }
      await onRefreshAll();
    } finally {
      setBusy?.(null);
    }
  };

  const stopJob = () =>
    control(
      'stop',
      () => post('/controller/stop', {}, { timeoutMs: 15000 }),
      'EMERGENCY STOP: automation halted, inputs released, stop latched. Nothing resumes until you reset the stop and start again.',
    );

  const resetStop = () => control('reset-stop', () => post('/controller/reset-stop', {}), 'Stop latch reset. Nothing resumed automatically.');

  const move = async (direction: string) => {
    if (!project) return;
    setLocalError('');
    if (direction === 'stop') {
      try {
        await post('/controller/movement/stop', {});
        onToast?.('Stop Movement sent. Held movement inputs released.');
        await onRefreshAll();
      } catch (err: any) {
        setLocalError(err?.message || 'Stop Movement failed.');
      }
      return;
    }
    setManualBusy(direction);
    try {
      await post('/controller/movement', { project_id: project.id, direction, duration_ms: moveMs });
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Movement request failed.');
    } finally {
      setManualBusy('');
    }
  };

  const look = async (dx: number, dy: number) => {
    if (!project) return;
    setLocalError('');
    setManualBusy('look');
    try {
      await post('/controller/look', { project_id: project.id, dx, dy });
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Look request failed.');
    } finally {
      setManualBusy('');
    }
  };

  const capture = () =>
    control('capture', () => post('/controller/screenshot', { project_id: project?.id || null }, { timeoutMs: 0 }), 'Screenshot captured.');

  const permissions = controller?.permissions || {};
  const permsOk = permissions.simulated || (permissions.screen_recording && permissions.accessibility);

  return (
    <div className="space-y-4">
      <AutoBuildPanel controller={controller} onRefreshAll={onRefreshAll} onToast={onToast} />
      {/* Controls */}
      <Panel kicker="Automation" title="Job controls" icon={<Gauge size={15} className="text-mcb-400" />} bodyClass="space-y-3 p-3">
        <div className="flex items-center justify-between gap-2">
          <StateBadge state={state} />
          <span className="font-mono text-[10px] uppercase tracking-wider text-ink-300">{controller?.owner === 'ai' ? 'AI has control' : 'You have control'}</span>
        </div>

        <div className="grid grid-cols-2 gap-2">
          {state === 'paused' ? (
            <button className="btn btn-primary col-span-2 py-2.5" onClick={() => resumeJob(false)} disabled={!!busy} title="Recheck the screenshot, focus, mode and approvals before continuing">
              {busy === 'resume' ? <Spinner /> : <Play size={16} />} Resume job
            </button>
          ) : (
            <button
              className="btn btn-primary col-span-2 py-2.5"
              onClick={startJob}
              disabled={!canStart.allowed || !!busy || !!activeJob}
              title={canStart.allowed ? 'Start the approved plan' : canStart.reasons.join(' ')}
            >
              {busy === 'start' ? <Spinner /> : <Play size={16} />} {state === 'completed' ? 'Start new run' : 'Start build'}
            </button>
          )}
          <button className="btn" onClick={pauseJob} disabled={busy === 'pause' || !(state === 'running' || state === 'waiting_approval')} title="Stop scheduling actions, release inputs, cancel queued actions and save a checkpoint">
            {busy === 'pause' ? <Spinner /> : <Pause size={14} />} Pause
          </button>
          <button className="btn btn-danger" onClick={stopJob} disabled={busy === 'stop'} title="Immediately cancel queued actions, release all held inputs and latch automation off">
            {busy === 'stop' ? <Spinner /> : <Square size={14} />} STOP
          </button>
        </div>

        {state === 'stopped' && (
          <div className="rounded-lg border border-mcb-500/50 bg-mcb-500/10 p-2.5">
            <div className="flex items-start gap-2 text-xs text-mcb-100">
              <ShieldAlert size={15} className="mt-0.5 shrink-0 text-mcb-400" />
              <div>
                <div className="font-semibold text-white">Emergency stop is latched</div>
                <div className="mt-0.5 text-[11px] leading-relaxed text-ink-200">{controller?.stop_reason || 'Automation stopped.'} Nothing will run until you verify the world and reset the latch.</div>
              </div>
            </div>
            <button className="btn btn-sm mt-2 w-full" onClick={resetStop} disabled={busy === 'reset-stop'}>
              {busy === 'reset-stop' ? <Spinner /> : <RotateCcw size={13} />} Reset stop (does not resume)
            </button>
          </div>
        )}

        {state === 'paused' && (
          <div className="rounded-lg border border-warn/40 bg-warn/10 px-2.5 py-2 text-[11px] leading-relaxed text-amber-50">
            <span className="font-semibold">Paused safely.</span> {controller?.pause_reason || 'No input is being sent.'}
          </div>
        )}

        {confirmResume && (
          <div className="rounded-lg border border-warn/50 bg-warn/10 p-2.5 text-[11px] text-amber-50">
            <div className="font-semibold">Confirmation required before resuming</div>
            <ul className="mt-1 list-disc space-y-1 pl-4">
              {(confirmResume.reasons || [confirmResume.message]).map((r: string, i: number) => <li key={i}>{r}</li>)}
            </ul>
            <div className="mt-2 flex gap-1.5">
              <button className="btn btn-sm btn-primary" onClick={() => resumeJob(true)} disabled={busy === 'resume'}>{busy === 'resume' ? <Spinner /> : <Check size={13} />} Confirm & resume</button>
              <button className="btn btn-sm" onClick={() => setConfirmResume(null)}>Cancel</button>
            </div>
          </div>
        )}

        {!canStart.allowed && state !== 'paused' && state !== 'stopped' && (
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 p-2.5">
            <div className="label mb-1">Start is blocked until</div>
            <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-ink-200">
              {canStart.reasons.map((r: string, i: number) => <li key={i}>{r}</li>)}
            </ul>
          </div>
        )}

        {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}

        {controller?.job_id && (
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-2.5 py-2 text-[11px] text-ink-300">
            <div className="flex justify-between gap-2"><span>Job</span><span className="font-mono text-ink-100">{controller.job_id}</span></div>
            <div className="mt-1 flex justify-between gap-2"><span>Step</span><span className="text-right text-ink-100">{controller.step_title || controller.current_task || '—'}</span></div>
            {controller.total_actions_planned > 0 && (
              <div className="mt-1 flex justify-between gap-2"><span>Verified actions</span><span className="font-mono text-ink-100">{controller.verified_actions} / {controller.total_actions_planned}</span></div>
            )}
          </div>
        )}

        {mode === 'survival' && !plan?.materials_ready && (
          <div className="rounded-lg border border-warn/30 bg-warn/5 px-2.5 py-2 text-[11px] text-amber-100">Survival: complete the Materials checklist and click Ready to Build before Start is allowed.</div>
        )}
      </Panel>

      {/* Pending approvals */}
      <Panel
        kicker="Authorization"
        title={`Pending approvals${pendingApprovals.length ? ` (${pendingApprovals.length})` : ''}`}
        icon={<Shield size={15} className="text-mcb-400" />}
        bodyClass="space-y-2.5 p-3"
      >
        {pendingApprovals.length === 0 ? (
          <div className="py-2 text-center text-xs leading-relaxed text-ink-400">No approvals are waiting. Placements, removals, mining, guided aim and worksite starts ask for approval when proposed.</div>
        ) : (
          pendingApprovals.map((ap: any) => (
            <ApprovalCard key={ap.id} ap={ap} controller={controller} detail={detail} onRefreshAll={onRefreshAll} onOpenPlan={onOpenPlan} onPause={pauseJob} onError={onError} onToast={onToast} busy={busy} setBusy={setBusy} />
          ))
        )}
        <div className="text-[10px] leading-relaxed text-ink-500">Voice or chat cannot approve actions. Use the buttons on each card. Approvals apply only to the specific described action or bounded iteration.</div>
      </Panel>

      {/* Manual controls */}
      <Panel
        kicker="Shared control"
        title={mode === 'creative' ? 'Creative movement & flight' : 'Survival ground movement'}
        icon={<Hand size={15} className="text-mcb-400" />}
        right={controller?.owner === 'user' ? <Badge tone="cyan">You control</Badge> : <Badge tone="muted">AI control</Badge>}
        bodyClass="space-y-3 p-3"
      >
        <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-2.5 py-2 text-[11px] leading-relaxed text-ink-300">
          Each press is a queued, bounded tap ({moveMs} ms). It waits up to 15 s for Minecraft focus. Taking manual control pauses automated input. A fresh screenshot is captured before AI control resumes.
        </div>
        {controller?.manual_focus_waiting && (
          <div className="rounded-md border border-warn/40 bg-warn/10 px-2.5 py-1.5 text-[11px] text-amber-100">Waiting for Minecraft focus to send your queued input…</div>
        )}
        <div className="flex items-center justify-between gap-2">
          <span className="label">Tap duration</span>
          <div className="flex gap-1">
            {[250, 500, 900].map((ms) => (
              <button key={ms} className={`btn btn-sm px-2 ${moveMs === ms ? 'border-mcb-500/60 bg-mcb-500/20 text-white' : ''}`} onClick={() => setMoveMs(ms)}>{ms} ms</button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-3 gap-1.5">
          <span />
          <button className="btn py-2" onClick={() => move('forward')} disabled={!!manualBusy || !project} title="Hold W for a bounded tap"><ArrowUp size={15} /> Forward</button>
          <span />
          <button className="btn py-2" onClick={() => move('left')} disabled={!!manualBusy || !project} title="Strafe left (A)"><ArrowLeft size={15} /> Left</button>
          <button className="btn py-2" onClick={() => move('back')} disabled={!!manualBusy || !project} title="Hold S for a bounded tap"><ArrowDown size={15} /> Back</button>
          <button className="btn py-2" onClick={() => move('right')} disabled={!!manualBusy || !project} title="Strafe right (D)"><ArrowRight size={15} /> Right</button>
        </div>
        {mode === 'creative' ? (
          <div className="grid grid-cols-2 gap-1.5">
            <button className="btn py-2" onClick={() => move('ascend')} disabled={!!manualBusy || !project} title="Creative flight ascend (Space)"><MoveUp size={15} /> Ascend</button>
            <button className="btn py-2" onClick={() => move('descend')} disabled={!!manualBusy || !project} title="Creative flight descend (Shift)"><ArrowDown size={15} /> Descend</button>
          </div>
        ) : (
          <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-2.5 py-2 text-[11px] leading-relaxed text-ink-400">
            Flight is not available in Survival. Use the ground movement buttons above; there is no jump or flight control.
          </div>
        )}
        <div className="grid grid-cols-4 gap-1.5">
          <button className="btn btn-sm py-2" onClick={() => look(-140, 0)} disabled={!!manualBusy || !project} title="Turn left">↶ Look L</button>
          <button className="btn btn-sm py-2" onClick={() => look(140, 0)} disabled={!!manualBusy || !project} title="Turn right">Look R ↷</button>
          <button className="btn btn-sm py-2" onClick={() => look(0, -100)} disabled={!!manualBusy || !project} title="Look up">↑ Up</button>
          <button className="btn btn-sm py-2" onClick={() => look(0, 100)} disabled={!!manualBusy || !project} title="Look down">↓ Down</button>
        </div>
        <button className="btn w-full border-mcb-500/40 text-mcb-200 hover:bg-mcb-500/10" onClick={() => move('stop')} disabled={!project} title="Release held movement inputs"><CircleStop size={15} /> Stop Movement</button>
        {manualBusy && <div className="flex items-center gap-1.5 text-[11px] text-ink-300"><Spinner /> Sending {manualBusy}…</div>}
      </Panel>

      {/* Safety status */}
      <Panel kicker="Safety interlock" title="Status & environment" icon={<Shield size={15} className="text-mcb-400" />} bodyClass="p-3">
        <div className="space-y-0.5">
          <KV k="Controller backend">{app?.simulated ? <span className="text-warn">Simulated (no real input)</span> : app?.backend_label || app?.backend || '—'}</KV>
          <KV k="Game mode"><Badge tone={mode === 'creative' ? 'cyan' : 'amber'}>{mode}</Badge></KV>
          <KV k="Minecraft window">{controller?.game_focused ? <span className="text-signal">Focused</span> : <span className="text-ink-300">{controller?.foreground_app?.name ? `Not focused (${controller.foreground_app.name})` : 'Unknown'}</span>}</KV>
          <KV k="Permissions">
            {app?.simulated ? (
              <Badge tone="green">Simulated backend</Badge>
            ) : permsOk ? (
              <Badge tone="green">Screen + Accessibility OK</Badge>
            ) : (
              <span className="text-warn">{!permissions.screen_recording ? 'Screen Recording missing' : ''}{!permissions.screen_recording && !permissions.accessibility ? ' · ' : ''}{!permissions.accessibility ? 'Accessibility missing' : ''}</span>
            )}
          </KV>
          <KV k="Global hotkey">
            {controller?.hotkey?.available ? <Badge tone="green">{controller.hotkey.label}</Badge> : <span className="text-warn" title={controller?.hotkey?.error || ''}>Not armed (web STOP works)</span>}
          </KV>
          <KV k="PyAutoGUI fail-safe"><span className="text-ink-200">Corner-of-screen abort (real backend)</span></KV>
          <KV k="Creative calibration">
            {mode !== 'creative' ? (
              <span className="text-ink-400">Not used in Survival</span>
            ) : controller?.calibration?.creative_search && controller?.calibration?.creative_first_result ? (
              <Badge tone="green">2 / 2 points saved</Badge>
            ) : (
              <button className="btn btn-sm" onClick={onOpenCalibration}><Crosshair size={12} /> Calibrate</button>
            )}
          </KV>
          <KV k="Held inputs">
            {controller?.held_inputs?.keys?.length || controller?.held_inputs?.buttons?.length ? (
              <span className="text-warn">{[...(controller.held_inputs.keys || []), ...(controller.held_inputs.buttons || [])].join(', ')}</span>
            ) : (
              <span className="text-ink-300">None</span>
            )}
          </KV>
          <KV k="Live browsers"><span className="font-mono">{controller?.ws_clients ?? '—'}</span></KV>
        </div>
        {!app?.simulated && (!permissions.screen_recording || !permissions.accessibility) && (
          <div className="mt-2 rounded-lg border border-warn/40 bg-warn/10 p-2.5 text-[11px] leading-relaxed text-amber-50">
            <AlertTriangle size={13} className="mr-1 inline text-warn" />
            {!permissions.screen_recording && 'Grant Screen Recording to the controller launcher in System Settings → Privacy & Security. '}
            {!permissions.accessibility && 'Grant Accessibility to the same launcher. '}
            Then restart the controller. No input is sent until both are allowed.
          </div>
        )}
        <div className="mt-2 flex flex-wrap gap-1.5">
          {mode === 'creative' && <button className="btn btn-sm" onClick={onOpenCalibration}><Crosshair size={12} /> Calibration overlay</button>}
          <button className="btn btn-sm" onClick={capture} disabled={busy === 'capture' || state === 'running' || state === 'waiting_approval'}>{busy === 'capture' ? <Spinner /> : <Camera size={12} />} {busy === 'capture' ? 'Waiting for focus…' : 'Fresh capture'}</button>
          {detail?.recovery && <button className="btn btn-sm border-warn/50 text-warn" onClick={() => onOpenRecovery(detail.recovery)}><RotateCcw size={12} /> Recovery</button>}
        </div>
        {detail?.latest_checkpoint && (
          <div className="mt-2 rounded-lg border border-ink-700 bg-ink-900/60 px-2.5 py-2 text-[11px] text-ink-300">
            <div className="label mb-1">Last checkpoint</div>
            <div className="text-ink-100">{detail.latest_checkpoint.last_verified_action || 'No verified action yet'}</div>
            <div className="mt-0.5 font-mono text-[10px]">{formatTime(detail.latest_checkpoint.timestamp)} · {detail.latest_checkpoint.completed_step_ids?.length || 0} completed steps</div>
          </div>
        )}
      </Panel>
    </div>
  );
}
