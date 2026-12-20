import React, { useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Camera,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Eye,
  FileText,
  ImagePlus,
  HelpCircle,
  Layers,
  Loader2,
  Pencil,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
  X,
} from 'lucide-react';
import { ApiError, formatDateTime, formatTime, post, relativeTime, screenshotUrl, uploadImages, patch, del, referenceUrl } from '../api';
import { Badge, EmptyState, ErrorBanner, KV, Modal, Panel, RiskBadge, Spinner, StateBadge, StatusDot, Toggle } from '../ui';

function pct(n: number, d: number) {
  if (!d) return 0;
  return Math.round((n / d) * 100);
}

function StepIcon({ status }: { status: string }) {
  if (status === 'completed') return <CheckCircle2 size={13} className="shrink-0 text-signal" />;
  if (status === 'in_progress') return <Loader2 size={13} className="shrink-0 animate-spin text-mcb-400" />;
  return <Circle size={13} className="shrink-0 text-ink-500" />;
}

function liveStatus(opts: { wsConnected: boolean; meta: any; controller: any }) {
  const { wsConnected, meta, controller } = opts;
  if (!meta) return { label: 'NO FEED', detail: 'No screenshot captured yet', tone: 'muted' as const };
  const ts = meta.created_at ? new Date(meta.created_at).getTime() : 0;
  const age = ts ? (Date.now() - ts) / 1000 : Infinity;
  if (!wsConnected) return { label: 'OFFLINE', detail: 'Live link lost — this image may be stale', tone: 'red' as const };
  if (controller?.state === 'idle' && age > 90) return { label: 'STALE', detail: 'No fresh capture while idle', tone: 'amber' as const };
  if (age > 45) return { label: 'STALE', detail: 'Screenshot is older than 45 seconds', tone: 'amber' as const };
  return { label: 'LIVE', detail: 'Streamed from controller', tone: 'green' as const };
}

function MissionStrip({ detail, controller, provider, voice, wsConnected, app }: any) {
  const plan = detail?.plan;
  const steps = (plan?.steps || []).filter((s: any) => s.action);
  const done = steps.filter((s: any) => s.status === 'completed').length;
  const suggestion = (detail?.suggestions || []).find((s: any) => s.status === 'proposed');
  const pending = detail?.pending_approvals?.length || 0;
  const safetyTone = controller?.state === 'stopped' ? 'red' : controller?.state === 'paused' ? 'amber' : pending ? 'amber' : controller?.worker_alive ? 'green' : 'default';
  const safetyText = controller?.state === 'stopped' ? 'STOP LATCHED — reset required' : controller?.state === 'paused' ? 'Paused safely' : pending ? 'Waiting for approval' : controller?.worker_alive ? 'Automation active, inputs bounded' : 'Idle — no automation active';
  const providerExternal = provider?.is_external;
  return (
    <div className="grid grid-cols-2 gap-2 md:grid-cols-3 xl:grid-cols-6">
      <div className="panel px-3 py-2.5">
        <div className="label">Current project</div>
        <div className="mt-1 truncate font-display text-sm font-semibold text-white" title={detail?.project?.name}>{detail?.project?.name || 'None yet'}</div>
        <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-ink-300">
          <Badge tone={detail?.project?.mode === 'creative' ? 'cyan' : 'amber'}>{detail?.project?.mode || '—'}</Badge>
          {detail?.project?.style && <span className="truncate">{detail.project.style}</span>}
        </div>
      </div>
      <div className="panel px-3 py-2.5">
        <div className="label">Build progress</div>
        <div className="mt-1 font-display text-sm font-semibold text-white">{steps.length ? `${done} / ${steps.length} steps` : 'No plan'}</div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink-700">
          <div className="h-full rounded-full bg-gradient-to-r from-mcb-600 to-mcb-400 transition-all" style={{ width: `${pct(done, steps.length)}%` }} />
        </div>
        <div className="mt-1 font-mono text-[10px] text-ink-300">{steps.length ? `${pct(done, steps.length)}% of executable steps` : 'Generate a plan to begin'}</div>
      </div>
      <div className="panel px-3 py-2.5">
        <div className="label">Current phase</div>
        <div className="mt-1 truncate font-display text-sm font-semibold text-white" title={controller?.phase_title || ''}>{controller?.phase_title || '—'}</div>
        <div className="mt-0.5 truncate text-[11px] text-ink-300">{controller?.step_title || 'No step in progress'}</div>
      </div>
      <div className="panel px-3 py-2.5">
        <div className="label">AI provider</div>
        <div className="mt-1 truncate font-display text-sm font-semibold text-white" title={provider?.active_label}>{provider?.active_label || '—'}</div>
        <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-ink-300">
          <span className="truncate">{provider?.active_model || '—'}</span>
          <Badge tone={providerExternal ? 'amber' : 'green'}>{providerExternal ? 'External' : 'Local'}</Badge>
        </div>
        {provider?.status && (
          <div className={`mt-0.5 text-[10px] ${provider.status.ok ? 'text-signal' : 'text-warn'}`}>Last test: {provider.status.ok ? 'OK' : 'Failed'}</div>
        )}
      </div>
      <div className="panel px-3 py-2.5">
        <div className="label">Safety status</div>
        <div className="mt-1 flex items-center gap-1.5">
          <StatusDot tone={safetyTone === 'green' ? 'ok' : safetyTone === 'amber' ? 'warn' : safetyTone === 'red' ? 'bad' : 'neutral'} pulse={safetyTone === 'red'} />
          <span className="truncate font-display text-sm font-semibold text-white">{controller?.state === 'stopped' ? 'STOP LATCHED' : safetyText}</span>
        </div>
        <div className="mt-0.5 text-[11px] text-ink-300">
          {pending} pending approval{pending === 1 ? '' : 's'} · {safetyTone === 'green' ? 'input gated' : 'no input'}
        </div>
      </div>
      <div className="panel px-3 py-2.5">
        <div className="label">Voice & link</div>
        <div className="mt-1 flex items-center gap-1.5">
          <StatusDot tone={voice?.ttsSupported ? (voice.speaking ? 'bad' : listeningOrIdle(voice)) : 'neutral'} pulse={voice?.listening || voice?.speaking} />
          <span className="truncate font-display text-sm font-semibold text-white">
            {!voice?.ttsSupported ? 'Voice unsupported' : voice.speaking ? 'Speaking…' : voice.listening ? 'Listening…' : 'Voice ready'}
          </span>
        </div>
        <div className="mt-0.5 flex items-center gap-1 text-[11px] text-ink-300">
          <Badge tone={wsConnected ? 'green' : 'red'}>{wsConnected ? 'Live link' : 'Link lost'}</Badge>
          <span className="truncate">{latestSuggestionText(suggestion)}</span>
        </div>
      </div>
    </div>
  );
}

function listeningOrIdle(voice: any): 'ok' | 'neutral' {
  return voice?.ttsSupported ? 'ok' : 'neutral';
}

function latestSuggestionText(suggestion: any) {
  if (!suggestion) return 'No suggestion yet';
  return `Suggestion: ${suggestion.title}`;
}

export function Workspace({
  detail,
  controller,
  provider,
  voice,
  wsConnected,
  app,
  general,
  activeJob,
  onRefreshAll,
  onOpenNewBuild,
  onOpenPlan,
  onGeneratePlan,
  onRefreshScreenshot,
  onOpenRecovery,
  onOpenScreenshot,
  onToast,
  onError,
  setBusy,
  busy,
}: any) {
  const [uploading, setUploading] = useState(false);
  const [evalBusy, setEvalBusy] = useState(false);
  const [askOpen, setAskOpen] = useState<string | null>(null);
  const [askAnswers, setAskAnswers] = useState<Record<string, string>>({});
  const [editTarget, setEditTarget] = useState<any | null>(null);
  const [editForm, setEditForm] = useState<any>({});
  const [planOpen, setPlanOpen] = useState(true);
  const [phasesOpen, setPhasesOpen] = useState<Record<string, boolean>>({});
  const [captureBusy, setCaptureBusy] = useState(false);
  const [deleteImageBusy, setDeleteImageBusy] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const project = detail?.project;
  const plan = detail?.plan;
  const steps = useMemo(() => (plan?.steps || []).filter((s: any) => s.action), [plan]);
  const doneSteps = steps.filter((s: any) => s.status === 'completed').length;
  const activeStepId = controller?.step_id;
  const screenshots = detail?.screenshots || [];
  const latestShot = screenshots[0] || null;
  const stale = liveStatus({ wsConnected, meta: latestShot, controller });
  const suggestions = detail?.suggestions || [];
  const pendingApproval = controller?.pending_approval || detail?.pending_approvals?.[0] || null;
  const pendingCount = detail?.pending_approvals?.length || 0;
  const invObs = detail?.latest_inventory_observation;
  const phases = plan?.phases || [];
  const mode = project?.mode || 'creative';

  const doUpload = async (files: FileList | null) => {
    if (!files || !files.length || !project) return;
    setUploading(true);
    try {
      await uploadImages(project.id, Array.from(files));
      onToast?.(`${files.length} reference image${files.length === 1 ? '' : 's'} uploaded. Regenerate the plan to use them.`);
      await onRefreshAll();
    } catch (err: any) {
      onError?.(err?.message || 'Image upload failed.');
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const deleteImage = async (imageId: string) => {
    if (!project) return;
    setDeleteImageBusy(imageId);
    try {
      await del(`/projects/${project.id}/references/${imageId}`);
      onToast?.('Reference image removed.');
      await onRefreshAll();
    } catch (err: any) {
      onError?.(err?.message || 'Could not remove image.');
    } finally {
      setDeleteImageBusy(null);
    }
  };

  const evaluateSuggestions = async () => {
    if (!project) return;
    setEvalBusy(true);
    try {
      const res = await post(`/projects/${project.id}/suggestions/evaluate`);
      onToast?.(res?.created ? `${res.created} new suggestion${res.created === 1 ? '' : 's'}.` : 'No new suggestions right now.');
      await onRefreshAll();
    } catch (err: any) {
      onError?.(err?.message || 'Suggestion review failed.');
    } finally {
      setEvalBusy(false);
    }
  };

  const suggestionAction = async (s: any, action: 'accept' | 'reject' | 'ask') => {
    setBusy?.(`suggestion-${action}-${s.id}`);
    try {
      if (action === 'ask') {
        const question = askAnswers[s.id]?.trim() || 'Why do you suggest this?';
        const res = await post(`/suggestions/${s.id}/ask`, { question });
        setAskAnswers((prev) => ({ ...prev, [s.id]: '' }));
        setAskOpen(null);
        onToast?.(res.answer || res.message || 'No answer available.');
        await onRefreshAll();
      } else {
        await post(`/suggestions/${s.id}/${action}`);
        if (action === 'accept') {
          onToast?.('Suggestion accepted. The plan was revised and now needs review and approval again.');
          setPlanOpen(true);
        } else {
          onToast?.('Suggestion rejected.');
        }
        await onRefreshAll();
      }
    } catch (err: any) {
      if (action === 'ask' && err?.message) {
        setAskAnswers((prev) => ({ ...prev, [s.id]: '' }));
        onToast?.(err.message);
        await onRefreshAll();
      } else {
        onError?.(err?.message || `Suggestion ${action} failed.`);
      }
    } finally {
      setBusy?.(null);
    }
  };

  const openEditSuggestion = (s: any) => {
    setEditTarget(s);
    setEditForm({ title: s.title || '', what: s.what || '', why: s.why || '', expected_visual: s.expected_visual || '', material_impact: s.material_impact || '' });
  };

  const saveEditSuggestion = async () => {
    if (!editTarget) return;
    setBusy?.('suggestion-edit');
    try {
      await patch(`/suggestions/${editTarget.id}`, editForm);
      onToast?.('Suggestion edited.');
      setEditTarget(null);
      await onRefreshAll();
    } catch (err: any) {
      onError?.(err?.message || 'Could not edit suggestion.');
    } finally {
      setBusy?.(null);
    }
  };

  const captureNow = async () => {
    if (!project) return;
    setCaptureBusy(true);
    try {
      await post('/controller/screenshot', { project_id: project.id }, { timeoutMs: 0 });
      await onRefreshAll();
    } catch (err: any) {
      onError?.(err?.message || 'Screenshot capture failed.');
    } finally {
      setCaptureBusy(false);
    }
  };

  if (!project) {
    return (
      <div className="grid-tex rounded-xl border border-dashed border-ink-700 bg-ink-850/50 px-6 py-14">
        <EmptyState
          icon={<Layers size={34} />}
          title="Start your first build"
          text="Describe a structure, add reference images, and review a plan. No game input is sent until you approve the plan, press Start, and confirm the worksite."
          action={
            <button className="btn btn-primary" onClick={onOpenNewBuild}>
              <Wand2 size={15} /> Create a New Build
            </button>
          }
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <MissionStrip detail={detail} controller={controller} provider={provider} voice={voice} wsConnected={wsConnected} app={app} />

      {detail.recovery && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warn/40 bg-warn/10 px-4 py-3">
          <div className="flex items-start gap-2 text-sm text-amber-100">
            <ShieldAlert size={17} className="mt-0.5 shrink-0 text-warn" />
            <div>
              <div className="font-semibold">Recovery is available for this project's last job</div>
              <div className="text-xs text-amber-100/80">The job is {detail.recovery.job.status}. Nothing resumes automatically. Review a fresh screenshot and confirm the world before continuing.</div>
            </div>
          </div>
          <button className="btn btn-sm border-warn/50 bg-warn/20 text-amber-50 hover:bg-warn/30" onClick={() => onOpenRecovery(detail.recovery)}>
            <RotateCcw size={14} /> Review recovery
          </button>
        </div>
      )}

      {controller?.state === 'paused' && !detail.recovery && (
        <div className="flex items-start gap-2 rounded-xl border border-warn/40 bg-warn/10 px-4 py-3 text-sm text-amber-100">
          <AlertTriangle size={17} className="mt-0.5 shrink-0 text-warn" />
          <div>
            <div className="font-semibold">Job paused</div>
            <div className="text-xs text-amber-100/80">{controller.pause_reason || 'Automation is paused. All inputs were released.'} Use Resume in the control rail; the environment is rechecked first.</div>
          </div>
        </div>
      )}

      <div className="grid gap-4 2xl:grid-cols-[minmax(0,1fr)_330px]">
        <div className="min-w-0 space-y-4">
          {/* Live preview */}
          <Panel
            kicker="Live Minecraft preview"
            title={project.name}
            icon={<Eye size={15} className="text-mcb-400" />}
            right={
              <>
                <Badge tone={stale.tone}>{stale.label}</Badge>
                {latestShot?.simulated && <Badge tone="amber">Simulated</Badge>}
                <button className="btn btn-sm" onClick={captureNow} disabled={captureBusy || controller?.state === 'running' || controller?.state === 'waiting_approval'} title="Wait for Minecraft focus and capture a fresh screenshot">
                  {captureBusy ? <Spinner /> : <Camera size={13} />} {captureBusy ? 'Capturing…' : 'Capture'}
                </button>
              </>
            }
            bodyClass="p-0"
          >
            <div className="relative aspect-video w-full overflow-hidden bg-[#07090d]">
              {latestShot ? (
                <img
                  key={latestShot.id}
                  src={screenshotUrl(latestShot.id)}
                  alt={`Minecraft ${latestShot.simulated ? 'simulated ' : ''}screenshot captured ${formatDateTime(latestShot.created_at)}`}
                  className="h-full w-full object-contain"
                />
              ) : (
                <div className="grid-tex flex h-full w-full flex-col items-center justify-center gap-2 text-center">
                  <Camera size={30} className="text-ink-500" />
                  <div className="font-display text-sm font-semibold text-ink-100">No screenshot yet</div>
                  <div className="max-w-sm text-xs leading-relaxed text-ink-300">
                    {app?.simulated
                      ? 'The controller is running the simulated backend. Click Capture to generate a clearly watermarked simulated screenshot.'
                      : 'Click Capture and switch to Minecraft within 20 seconds. The controller only takes screenshots of the visible game window.'}
                  </div>
                  <button className="btn btn-sm btn-primary mt-1" onClick={captureNow} disabled={captureBusy}>
                    {captureBusy ? <Spinner /> : <Camera size={13} />} Capture screenshot
                  </button>
                </div>
              )}
              {latestShot?.simulated && (
                <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 to-transparent px-3 pb-2 pt-8">
                  <span className="rounded border border-warn/60 bg-black/70 px-2 py-1 font-mono text-[10px] font-bold uppercase tracking-widest text-warn">Simulated backend — not real Minecraft footage</span>
                </div>
              )}
              {controller?.state === 'waiting_approval' && pendingApproval && (
                <div className="absolute left-3 top-3 max-w-xs rounded-lg border border-mcb-500/50 bg-black/80 px-3 py-2 backdrop-blur">
                  <div className="kicker mb-0.5 flex items-center gap-1"><span className="inline-block h-1.5 w-1.5 animate-blink rounded-full bg-mcb-400" /> Approval required</div>
                  <div className="text-xs font-medium text-white">{pendingApproval.title}</div>
                  <div className="text-[11px] text-ink-300">Use the approval card to approve or reject.</div>
                </div>
              )}
            </div>
            <div className="grid grid-cols-2 gap-x-4 gap-y-1 border-t border-ink-700/70 px-4 py-3 md:grid-cols-4">
              <div>
                <div className="label">Screenshot time</div>
                <div className="mt-0.5 text-xs text-ink-100">{latestShot ? `${formatTime(latestShot.created_at)} · ${relativeTime(latestShot.created_at)}` : 'Never'}</div>
                <div className="text-[10px] text-ink-500">{stale.detail}</div>
              </div>
              <div>
                <div className="label">Controller / owner</div>
                <div className="mt-0.5 flex items-center gap-1.5"><StateBadge state={controller?.state || 'idle'} /><span className="text-[10px] uppercase tracking-wider text-ink-300">{controller?.owner === 'ai' ? 'AI controls' : 'User controls'}</span></div>
              </div>
              <div>
                <div className="label">Selected game mode</div>
                <div className="mt-0.5"><Badge tone={mode === 'creative' ? 'cyan' : 'amber'}>{mode}</Badge> {controller?.calibration && mode === 'creative' && (!controller.calibration.creative_search || !controller.calibration.creative_first_result) && <Badge tone="amber">Calibration needed</Badge>}</div>
              </div>
              <div>
                <div className="label">Position / orientation</div>
                <div className="mt-0.5 text-xs text-ink-100">{invObs?.data?.position ? invObs.data.position : 'Unknown'}</div>
                <div className="text-[10px] text-ink-500">Only shown when a visual observation records it</div>
              </div>
              <div className="col-span-2 md:col-span-4">
                <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-ink-700/50 pt-2 text-xs">
                  <span className="text-ink-300">Last verified action: <span className="text-ink-100">{controller?.last_verified_action || 'None yet'}</span></span>
                  {controller?.held_inputs && (controller.held_inputs.keys?.length > 0 || controller.held_inputs.buttons?.length > 0) && (
                    <span className="text-warn">Held inputs: {[...(controller.held_inputs.keys || []), ...(controller.held_inputs.buttons || [])].join(', ')}</span>
                  )}
                  {controller?.game_focused === false && (
                    <span className="text-warn">Minecraft is not focused ({controller?.foreground_app?.name || 'unknown app'} is in front). Input waits for focus.</span>
                  )}
                  {app?.simulated && <span className="text-warn">Simulated backend: observations are not real gameplay.</span>}
                </div>
              </div>
            </div>
          </Panel>

          {/* Progress + plan */}
          {!plan ? (
            <Panel kicker="Step 2 · Plan" title="No plan exists yet" icon={<FileText size={15} className="text-mcb-400" />} bodyClass="p-4">
              <EmptyState
                icon={<Sparkles size={28} />}
                title="Generate a design plan"
                text={`The planner will interpret “${project.description?.slice(0, 140) || 'your brief'}” with the ${project.footprint_w}×${project.footprint_d} footprint and height ${project.height}. It creates phases, estimated materials and guided steps. Nothing is built until you review and approve it.`}
                action={
                  <div className="flex flex-wrap justify-center gap-2">
                    <button className="btn btn-primary" onClick={() => onGeneratePlan?.()} disabled={busy === 'generate-plan'}>
                      {busy === 'generate-plan' ? <Spinner /> : <Wand2 size={15} />} {busy === 'generate-plan' ? 'Generating plan…' : 'Generate plan'}
                    </button>
                    <button className="btn" onClick={onOpenPlan}>Edit project brief</button>
                  </div>
                }
              />
            </Panel>
          ) : (
            <Panel
              kicker={`Step 2 · Plan v${plan.version}`}
              title={plan.title}
              icon={<FileText size={15} className="text-mcb-400" />}
              right={
                <>
                  <Badge tone={plan.status === 'approved' ? 'green' : plan.status === 'completed' ? 'cyan' : 'amber'}>{plan.status}</Badge>
                  <button className="btn btn-sm" onClick={onOpenPlan}><Pencil size={12} /> Review / Edit</button>
                </>
              }
            >
              <div className="space-y-4 p-4">
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-3 py-2">
                    <div className="label">Mode</div>
                    <div className="mt-0.5 text-sm font-medium capitalize text-white">{plan.mode}</div>
                  </div>
                  <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-3 py-2">
                    <div className="label">Approx. dimensions</div>
                    <div className="mt-0.5 font-mono text-sm text-white">{plan.dimensions?.width} × {plan.dimensions?.depth} × {plan.dimensions?.height}</div>
                  </div>
                  <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-3 py-2">
                    <div className="label">Plan progress</div>
                    <div className="mt-0.5 font-mono text-sm text-white">{doneSteps} / {steps.length} steps</div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink-700"><div className="h-full rounded-full bg-mcb-500 transition-all" style={{ width: `${pct(doneSteps, steps.length)}%` }} /></div>
                  </div>
                  <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-3 py-2">
                    <div className="label">Approved</div>
                    <div className="mt-0.5 text-sm text-white">{plan.approved_at ? `${formatDateTime(plan.approved_at)}` : 'Not yet'}</div>
                    <div className="truncate text-[10px] text-ink-500">by {plan.approved_by || '—'}</div>
                  </div>
                </div>

                <div>
                  <div className="label mb-1">Design interpretation</div>
                  <p className="text-sm leading-relaxed text-ink-200">{plan.design_interpretation}</p>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <div>
                    <div className="label mb-1.5">Palette ({plan.palette?.length || 0})</div>
                    <div className="flex flex-wrap gap-1.5">
                      {(plan.palette || []).map((p: any) => (
                        <span key={p.minecraft_id || p.material} className="inline-flex items-center gap-1.5 rounded-md border border-ink-600 bg-ink-900/70 px-2 py-1 text-[11px] text-ink-100" title={p.notes || ''}>
                          <span className="font-mono text-[10px] text-mcb-300">#{p.creative_slot}</span>
                          {p.material}
                          {p.role && <span className="font-mono text-[9px] uppercase text-ink-500">{p.role}</span>}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div>
                    <div className="label mb-1.5">Current task</div>
                    <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-3 py-2 text-xs leading-relaxed text-ink-100">
                      <div className="font-medium text-white">{activeJob ? (controller?.step_title || activeJob.current_task || 'Waiting') : plan.completed_at ? 'Plan completed' : plan.status === 'approved' ? 'Ready to start' : 'Awaiting plan approval'}</div>
                      <div className="mt-0.5 text-ink-300">
                        {activeJob ? (controller?.current_task || `Step ${controller?.step_index ?? 0 + 1} of ${steps.length}`) : plan.completion_note || (plan.status === 'approved' ? 'Approved. Press Start in the control rail to request worksite confirmation.' : 'Review the plan, then approve it before any game input.')}
                      </div>
                    </div>
                  </div>
                </div>

                <div>
                  <button className="label mb-1.5 flex w-full items-center gap-1 text-left hover:text-white" onClick={() => setPlanOpen((v) => !v)}>
                    {planOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />} Phases & steps
                  </button>
                  {planOpen && (
                    <div className="space-y-1.5">
                      {phases.map((phase: any) => {
                        const pSteps = (plan.steps || []).filter((s: any) => s.phase_id === phase.id && s.action);
                        const isOpen = phasesOpen[phase.id] ?? phase.status === 'in_progress';
                        const phaseDone = pSteps.filter((s: any) => s.status === 'completed').length;
                        return (
                          <div key={phase.id} className="rounded-lg border border-ink-700/80 bg-ink-900/40">
                            <button className="flex w-full items-center gap-2 px-3 py-2 text-left" onClick={() => setPhasesOpen((prev) => ({ ...prev, [phase.id]: !isOpen }))}>
                              {isOpen ? <ChevronDown size={14} className="text-ink-500" /> : <ChevronRight size={14} className="text-ink-500" />}
                              <span className="min-w-0 flex-1">
                                <span className="block truncate text-xs font-medium text-ink-100">{phase.title}</span>
                                <span className="block text-[11px] text-ink-400">{phase.description}</span>
                              </span>
                              <Badge tone={phase.status === 'completed' ? 'green' : phase.status === 'in_progress' ? 'amber' : phase.kind === 'preparation' ? 'muted' : 'default'}>{phase.status.replace('_', ' ')}</Badge>
                              <span className="hidden font-mono text-[10px] text-ink-500 sm:inline">{pSteps.length ? `${phaseDone}/${pSteps.length}` : phase.kind === 'preparation' ? (mode === 'creative' ? 'n/a' : plan.materials_ready ? 'ready' : 'offline') : 'notes'}</span>
                            </button>
                            {isOpen && (
                              <div className="border-t border-ink-700/60 px-3 py-2">
                                {pSteps.length === 0 && (
                                  <div className="text-[11px] leading-relaxed text-ink-400">
                                    {phase.kind === 'preparation' ? (mode === 'creative' ? 'Creative mode needs no material gathering.' : plan.materials_ready ? 'Materials are marked ready.' : 'Survival preparation is handled in the Materials console and gathering checklist.') : phase.description}
                                  </div>
                                )}
                                <div className="space-y-1">
                                  {pSteps.map((s: any) => (
                                    <div key={s.id} className={`flex items-start gap-2 rounded px-1.5 py-1 ${activeStepId === s.id ? 'bg-mcb-500/10 ring-1 ring-mcb-500/30' : ''}`}>
                                      <span className="mt-0.5"><StepIcon status={s.status} /></span>
                                      <div className="min-w-0 flex-1">
                                        <div className="flex flex-wrap items-center gap-1.5">
                                          <span className={`text-xs ${s.status === 'completed' ? 'text-ink-300 line-through decoration-ink-600' : 'text-ink-100'}`}>{s.title}</span>
                                          {s.action?.action_type === 'place_at_crosshair' && <Badge tone="amber">guided aim</Badge>}
                                          {s.repeat > 1 && <Badge tone="muted">{s.completed_iterations || 0}/{s.repeat}</Badge>}
                                          {s.requires_approval && <Badge tone="red">approval</Badge>}
                                        </div>
                                        {activeStepId === s.id && <div className="mt-0.5 whitespace-pre-line text-[11px] text-ink-300">{s.target_hint || s.description}</div>}
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>

                {(plan.uncertainties?.length > 0 || plan.safety_considerations?.length > 0) && (
                  <div className="grid gap-3 md:grid-cols-2">
                    {plan.uncertainties?.length > 0 && (
                      <div className="rounded-lg border border-warn/25 bg-warn/5 px-3 py-2">
                        <div className="label mb-1 text-warn">Design uncertainties</div>
                        <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-ink-200">
                          {plan.uncertainties.slice(0, 6).map((u: string, i: number) => <li key={i}>{u}</li>)}
                        </ul>
                      </div>
                    )}
                    {plan.safety_considerations?.length > 0 && (
                      <div className="rounded-lg border border-signal/20 bg-signal/5 px-3 py-2">
                        <div className="label mb-1 text-signal">Safety considerations</div>
                        <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-ink-200">
                          {plan.safety_considerations.slice(0, 6).map((u: string, i: number) => <li key={i}>{u}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2 border-t border-ink-700/60 pt-3">
                  {plan.status !== 'approved' && (
                    <button className="btn btn-primary btn-sm" onClick={onOpenPlan}><Check size={13} /> Review & approve plan</button>
                  )}
                  <button className="btn btn-sm" onClick={onOpenPlan}><Pencil size={13} /> Edit / revise</button>
                  <button className="btn btn-sm" onClick={() => onGeneratePlan?.()} disabled={busy === 'generate-plan' || !!detail.active_job}>
                    {busy === 'generate-plan' ? <Spinner /> : <RefreshCw size={13} />} Regenerate
                  </button>
                  {detail.can_start && !detail.can_start.allowed && detail.can_start.reasons.length > 0 && (
                    <span className="text-[11px] text-ink-300">Start blocked: {detail.can_start.reasons[0]}</span>
                  )}
                </div>
              </div>
            </Panel>
          )}

          {/* References */}
          <Panel
            kicker="Step 1 · Inputs"
            title={`Reference images (${detail.images.length})`}
            icon={<ImagePlus size={15} className="text-mcb-400" />}
            right={
              <>
                <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" multiple className="hidden" onChange={(e) => doUpload(e.target.files)} />
                <button className="btn btn-sm" onClick={() => fileRef.current?.click()} disabled={uploading}>
                  {uploading ? <Spinner /> : <Upload size={13} />} {uploading ? 'Uploading…' : 'Add images'}
                </button>
              </>
            }
            bodyClass="p-3"
          >
            {detail.images.length === 0 ? (
              <div className="rounded-lg border border-dashed border-ink-700 px-4 py-5 text-center">
                <div className="text-xs text-ink-300">No reference images. PNG, JPEG or WebP, up to 8 MB each, {general?.max || 'max'} 6 per project. Images stay local unless an external vision provider is enabled by you.</div>
                <button className="btn btn-sm mt-2" onClick={() => fileRef.current?.click()}><ImagePlus size={13} /> Add reference images</button>
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
                {detail.images.map((img: any) => (
                  <div key={img.id} className="group relative overflow-hidden rounded-lg border border-ink-700 bg-ink-900">
                    <img src={referenceUrl(img.id)} alt={img.filename} className="aspect-[4/3] w-full object-cover" />
                    <div className="truncate px-2 py-1.5 text-[11px] text-ink-200" title={img.filename}>{img.filename}</div>
                    <div className="px-2 pb-1.5 font-mono text-[10px] text-ink-500">{img.width}×{img.height}</div>
                    <button
                      className="absolute right-1.5 top-1.5 rounded-md border border-ink-600 bg-black/70 p-1 text-ink-200 opacity-100 transition hover:border-mcb-500 hover:text-mcb-300 sm:opacity-0 sm:group-hover:opacity-100"
                      onClick={() => deleteImage(img.id)}
                      disabled={deleteImageBusy === img.id || !!detail.active_job}
                      title="Remove reference"
                      aria-label={`Remove ${img.filename}`}
                    >
                      {deleteImageBusy === img.id ? <Spinner size={12} /> : <Trash2 size={12} />}
                    </button>
                  </div>
                ))}
              </div>
            )}
            <div className="mt-2 text-[11px] text-ink-400">Uploading or changing images never starts construction. Regenerate the plan after adding references to include them.</div>
          </Panel>
        </div>

        {/* Suggestions column */}
        <div className="min-w-0 space-y-4">
          <Panel
            kicker="Build inspection"
            title="AI suggestions"
            icon={<Sparkles size={15} className="text-mcb-400" />}
            right={
              <button className="btn btn-sm" onClick={evaluateSuggestions} disabled={evalBusy || !!detail.active_job} title={detail.active_job ? 'Stop the active or paused job before requesting a review' : 'Review current plan and context for new suggestions'}>
                {evalBusy ? <Spinner /> : <RefreshCw size={13} />} Review now
              </button>
            }
            bodyClass="p-3"
          >
            {suggestions.length === 0 ? (
              <div className="px-1 py-4 text-center text-xs leading-relaxed text-ink-300">
                No suggestions yet. They are generated after plan creation and approval, or on demand. Reviews are deduplicated and prioritized for safety.
              </div>
            ) : (
              <div className="space-y-2.5">
                {suggestions.map((s: any) => {
                  const proposed = s.status === 'proposed';
                  return (
                    <article key={s.id} className={`rounded-lg border p-3 ${proposed ? 'border-ink-700 bg-ink-900/60' : 'border-ink-800 bg-ink-900/30 opacity-80'}`}>
                      <div className="flex items-start justify-between gap-2">
                        <h3 className="text-[13px] font-semibold leading-snug text-white">{s.title}</h3>
                        <Badge tone={proposed ? 'amber' : s.status === 'accepted' ? 'green' : s.status === 'rejected' ? 'red' : 'muted'}>{s.status}</Badge>
                      </div>
                      <div className="mt-2 space-y-1.5 text-[11px] leading-relaxed">
                        <div><span className="label mr-1">What</span><span className="text-ink-200">{s.what}</span></div>
                        <div><span className="label mr-1">Why</span><span className="text-ink-200">{s.why}</span></div>
                        <div><span className="label mr-1">Expected</span><span className="text-ink-200">{s.expected_visual}</span></div>
                        <div><span className="label mr-1">Materials</span><span className="text-ink-200">{s.material_impact}</span></div>
                      </div>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <RiskBadge level={s.risk_level} />
                        {s.changes_design && <Badge tone="amber">changes design</Badge>}
                        <Badge tone={s.approval_required ? 'red' : 'green'}>{s.approval_required ? 'approval required' : 'no approval needed'}</Badge>
                        {s.design_change_scope && <Badge tone="muted">{s.design_change_scope}</Badge>}
                      </div>
                      <div className="mt-1.5 text-[11px] text-ink-400">{s.plan_can_proceed ? 'The existing plan can proceed without it.' : 'The plan should be revised before continuing.'}</div>
                      {s.edited && <div className="mt-1 text-[10px] text-ink-500">Edited by you before review.</div>}
                      {s.answer && (
                        <div className="mt-2 rounded-md border border-signal/20 bg-signal/5 px-2.5 py-2 text-[11px] leading-relaxed text-ink-100">
                          <span className="label mr-1 text-signal">Answer</span>{s.answer}
                        </div>
                      )}
                      {s.error && <div className="mt-1 text-[11px] text-warn">{s.error}</div>}
                      {proposed && (
                        <>
                          <div className="mt-2.5 flex flex-wrap gap-1.5">
                            <button className="btn btn-sm btn-primary" onClick={() => suggestionAction(s, 'accept')} disabled={!!detail.active_job || !!busy}><Check size={12} /> Accept</button>
                            <button className="btn btn-sm" onClick={() => suggestionAction(s, 'reject')} disabled={!!detail.active_job || !!busy}><X size={12} /> Reject</button>
                            <button className="btn btn-sm btn-ghost" onClick={() => setAskOpen(askOpen === s.id ? null : s.id)}><HelpCircle size={12} /> Ask Why</button>
                            <button className="btn btn-sm btn-ghost" onClick={() => openEditSuggestion(s)} disabled={!!detail.active_job}><Pencil size={12} /> Edit</button>
                          </div>
                          {detail.active_job && <div className="mt-1.5 text-[10px] text-ink-400">Stop the active or paused job to change the plan.</div>}
                          {askOpen === s.id && (
                            <div className="mt-2 flex gap-1.5">
                              <input className="input py-1 text-xs" placeholder="Ask about this suggestion…" value={askAnswers[s.id] || ''} onChange={(e) => setAskAnswers((prev) => ({ ...prev, [s.id]: e.target.value }))} onKeyDown={(e) => e.key === 'Enter' && suggestionAction(s, 'ask')} />
                              <button className="btn btn-sm btn-signal" onClick={() => suggestionAction(s, 'ask')}><HelpCircle size={12} /> Ask</button>
                            </div>
                          )}
                        </>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </Panel>

          <Panel kicker="Vault" title="Recent inspection shots" icon={<Camera size={15} className="text-mcb-400" />} bodyClass="p-3">
            {screenshots.length === 0 ? (
              <div className="py-3 text-center text-xs text-ink-400">Screenshots are saved with checkpoints and pruned by the retention setting.</div>
            ) : (
              <div className="grid grid-cols-3 gap-1.5">
                {screenshots.slice(0, 9).map((shot: any) => (
                  <button key={shot.id} className="group relative overflow-hidden rounded-md border border-ink-700 bg-ink-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-mcb-400" onClick={() => onOpenScreenshot?.(shot)} title={`${shot.label || 'Screenshot'} · ${formatDateTime(shot.created_at)}`}>
                    <img src={screenshotUrl(shot.id)} alt={shot.label || 'Screenshot'} className="aspect-video w-full object-cover transition group-hover:opacity-80" loading="lazy" />
                    <span className="absolute inset-x-0 bottom-0 truncate bg-black/70 px-1 py-0.5 font-mono text-[9px] text-ink-100">{shot.label || 'shot'}</span>
                  </button>
                ))}
              </div>
            )}
          </Panel>
        </div>
      </div>

      {/* Edit suggestion modal */}
      <Modal
        open={!!editTarget}
        onClose={() => setEditTarget(null)}
        kicker="Refine suggestion"
        title="Edit suggestion before review"
        subtitle="Your edits are saved to the suggestion card. Accepting it later revises the plan and requires a new approval."
        footer={
          <>
            <button className="btn" onClick={() => setEditTarget(null)}>Cancel</button>
            <button className="btn btn-primary" onClick={saveEditSuggestion} disabled={busy === 'suggestion-edit'}>{busy === 'suggestion-edit' ? <Spinner /> : <Check size={14} />} Save edit</button>
          </>
        }
      >
        <div className="space-y-3">
          {[
            ['title', 'Title'],
            ['what', 'What to change'],
            ['why', 'Why it helps'],
            ['expected_visual', 'Expected visual result'],
            ['material_impact', 'Material impact'],
          ].map(([key, label]) => (
            <div key={key}>
              <label className="label mb-1 block">{label}</label>
              {key === 'title' ? (
                <input className="input" value={editForm[key] || ''} onChange={(e) => setEditForm((f: any) => ({ ...f, [key]: e.target.value }))} maxLength={140} />
              ) : (
                <textarea className="textarea min-h-[62px] text-xs" value={editForm[key] || ''} onChange={(e) => setEditForm((f: any) => ({ ...f, [key]: e.target.value }))} maxLength={800} />
              )}
            </div>
          ))}
        </div>
      </Modal>
    </div>
  );
}
