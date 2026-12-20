import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Hammer, Info, X } from 'lucide-react';
import { ApiError, del, get, patch, post, setCsrfToken } from './api';
import { useVoice } from './speech';
import type { Bootstrap, ControllerStatus, LogEntry, ProjectDetail, ProjectSummary, ProviderInfo } from './types';
import { AuthScreen } from './components/AuthScreen';
import { BlueprintPage } from './components/BlueprintPage';
import { BottomDock } from './components/BottomDock';
import { CalibrationModal, PlanReviewModal, RecoveryModal, ScreenshotModal } from './components/Modals';
import { RightRail } from './components/RightRail';
import { Sidebar } from './components/Sidebar';
import { TopBar } from './components/TopBar';
import { Workspace } from './components/Workspace';
import { HistoryPage, JobsPage, LogsPage, NewBuildPage, PlansPage, ProjectsPage, ProvidersPage, SettingsPage, VoiceSettingsPage } from './pages';
import { ErrorBanner, Spinner } from './ui';

interface Toast {
  id: number;
  message: string;
  tone: 'info' | 'success' | 'warn' | 'error';
}

function FocusWaitBanner({ focusWait, onDismiss }: { focusWait: { message: string; until: number } | null; onDismiss: () => void }) {
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!focusWait) return;
    const t = window.setInterval(() => setTick((v) => v + 1), 250);
    return () => window.clearInterval(t);
  }, [focusWait]);
  useEffect(() => {
    if (!focusWait) return;
    const remaining = focusWait.until - Date.now();
    if (remaining <= 0) {
      onDismiss();
      return;
    }
    const t = window.setTimeout(onDismiss, remaining);
    return () => window.clearTimeout(t);
  }, [focusWait, onDismiss]);
  if (!focusWait) return null;
  const remaining = Math.max(0, Math.ceil((focusWait.until - Date.now()) / 1000));
  return (
    <div className="flex items-start gap-2 rounded-xl border border-warn/50 bg-warn/10 px-4 py-3 text-sm text-amber-50 shadow-panel" role="status">
      <AlertTriangle size={17} className="mt-0.5 shrink-0 text-warn" />
      <div className="min-w-0 flex-1">
        <div className="font-semibold">Switch to Minecraft now — {remaining}s</div>
        <div className="text-xs leading-relaxed text-amber-100/90">{focusWait.message} No input is sent while another app has focus.</div>
      </div>
      <button className="rounded p-1 opacity-70 hover:opacity-100" onClick={onDismiss} aria-label="Dismiss focus prompt"><X size={14} /></button>
    </div>
  );
}

export default function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [authed, setAuthed] = useState(false);
  const [appInfo, setAppInfo] = useState<any>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [jobs, setJobs] = useState<any[]>([]);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [controller, setController] = useState<ControllerStatus | null>(null);
  const [provider, setProvider] = useState<ProviderInfo | null>(null);
  const [general, setGeneral] = useState<any>({});
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [logsBusy, setLogsBusy] = useState(false);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [view, setView] = useState('dashboard');
  const [wsConnected, setWsConnected] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [errorBanner, setErrorBanner] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const [chatError, setChatError] = useState('');
  const [focusWait, setFocusWait] = useState<{ message: string; until: number } | null>(null);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [mobileControls, setMobileControls] = useState(false);
  const [planModalOpen, setPlanModalOpen] = useState(false);
  const [recoveryModal, setRecoveryModal] = useState<any | null>(null);
  const [calibrationOpen, setCalibrationOpen] = useState(false);
  const [shotModal, setShotModal] = useState<any | null>(null);

  const projectIdRef = useRef<string | null>(null);
  const wsConnectedRef = useRef(false);
  const wsRef = useRef<WebSocket | null>(null);
  const refreshTimerRef = useRef<number | null>(null);
  const refreshingRef = useRef(false);
  const pendingRefreshRef = useRef(false);
  const pendingGeneralRef = useRef<any>({});
  const generalTimerRef = useRef<number | null>(null);
  const toastIdRef = useRef(0);
  const voiceRef = useRef<any>(null);
  const generalRef = useRef<any>({});
  const scheduleRefreshRef = useRef<() => void>(() => {});
  const focusWaitTimerRef = useRef<number | null>(null);

  const toast = useCallback((message: string, tone: Toast['tone'] = 'info') => {
    if (!message) return;
    const id = ++toastIdRef.current;
    setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
    window.setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), tone === 'error' ? 9000 : 6000);
  }, []);

  const handleError = useCallback((message: string) => {
    if (message) setErrorBanner(message);
  }, []);

  const loadLogs = useCallback(async () => {
    setLogsBusy(true);
    try {
      const res = await get('/logs?limit=400');
      setLogs(res.logs || []);
    } catch (err: any) {
      setErrorBanner(err?.message || 'Could not load activity logs.');
    } finally {
      setLogsBusy(false);
    }
  }, []);

  const refreshAll = useCallback(async (pid?: string | null) => {
    if (refreshingRef.current) {
      pendingRefreshRef.current = true;
      return;
    }
    refreshingRef.current = true;
    try {
      const target = pid === undefined ? projectIdRef.current : pid;
      const qs = target ? `?project_id=${encodeURIComponent(target)}` : '';
      let res: Bootstrap;
      try {
        res = await get<Bootstrap>(`/bootstrap${qs}`);
      } catch (err: any) {
        if (target && err?.status === 404) {
          projectIdRef.current = null;
          setProjectId(null);
          res = await get<Bootstrap>('/bootstrap');
        } else {
          throw err;
        }
      }
      setAppInfo(res.app);
      setProjects(res.projects || []);
      setJobs(res.jobs || []);
      setController(res.controller);
      setProvider(res.provider);
      setGeneral({ ...(res.general || {}), ...pendingGeneralRef.current });
      if (res.active_project) {
        setDetail(res.active_project);
        setProjectId(res.active_project.project.id);
        projectIdRef.current = res.active_project.project.id;
      } else {
        setDetail(null);
        setProjectId(null);
        projectIdRef.current = null;
      }
      const logsRes = await get('/logs?limit=400').catch(() => null);
      if (logsRes?.logs) setLogs(logsRes.logs);
    } finally {
      refreshingRef.current = false;
      if (pendingRefreshRef.current) {
        pendingRefreshRef.current = false;
        window.setTimeout(() => {
          refreshAll().catch((err) => setErrorBanner(err?.message || 'Refresh failed.'));
        }, 140);
      }
    }
  }, []);

  scheduleRefreshRef.current = () => {
    if (refreshTimerRef.current) window.clearTimeout(refreshTimerRef.current);
    refreshTimerRef.current = window.setTimeout(() => {
      refreshAll().catch((err) => setErrorBanner(err?.message || 'Refresh failed.'));
    }, 260);
  };

  // ---- session check & unauthorized handling
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const s = await get('/session', { skipAuthEvent: true });
        if (!cancelled && s.authenticated) {
          setCsrfToken(s.csrf_token);
          setAuthed(true);
        }
      } catch {
        /* not paired yet */
      } finally {
        if (!cancelled) setAuthChecked(true);
      }
    })();
    const onUnauthorized = () => {
      setAuthed(false);
      setAppInfo(null);
      setProjects([]);
      setJobs([]);
      setDetail(null);
      setController(null);
      setProvider(null);
      setLogs([]);
      setProjectId(null);
      projectIdRef.current = null;
      setWsConnected(false);
      wsConnectedRef.current = false;
      setPlanModalOpen(false);
      setRecoveryModal(null);
      setCalibrationOpen(false);
      setCsrfToken(null);
    };
    window.addEventListener('mcb:unauthorized', onUnauthorized);
    return () => {
      cancelled = true;
      window.removeEventListener('mcb:unauthorized', onUnauthorized);
    };
  }, []);

  // ---- initial load after pairing
  useEffect(() => {
    if (!authed) return;
    refreshAll(null).catch((err) => setErrorBanner(err?.message || 'Could not load controller state.'));
  }, [authed, refreshAll]);

  // ---- chat send (typed or voice transcript)
  async function sendChat(text: string, source: 'text' | 'voice' = 'text', confidence: number | null = null) {
    const pid = projectIdRef.current;
    if (!pid) {
      setChatError('Select or create a project first.');
      return;
    }
    setChatBusy(true);
    setChatError('');
    try {
      const res = await post(`/projects/${pid}/chat`, { message: text, source, confidence }, { timeoutMs: 0 });
      await refreshAll(pid);
      const reply = res?.reply || res?.assistant_message?.content || '';
      const meta = res?.assistant_message?.meta || {};
      const g = generalRef.current || {};
      if (reply && !meta.do_not_speak && g.voice_auto_speak && !g.voice_muted && g.voice_tts_enabled) {
        voiceRef.current?.speak(reply);
      }
      if (res?.requires_clarification) toast('Low-confidence speech: the assistant asked you to clarify. Nothing was changed.', 'warn');
    } catch (err: any) {
      setChatError(err?.message || 'Chat request failed.');
    } finally {
      setChatBusy(false);
    }
  }

  const voice = useVoice({
    settings: general,
    onTranscript: (text, confidence) => {
      void sendChat(text, 'voice', confidence);
    },
  });
  voiceRef.current = voice;
  generalRef.current = general;

  // ---- WebSocket live events
  useEffect(() => {
    if (!authed) return;
    let closed = false;
    let attempt = 0;
    let pingTimer: number | null = null;
    let reconnectTimer: number | null = null;
    let ws: WebSocket | null = null;

    const announce = (text: string) => {
      const g = generalRef.current || {};
      const v = voiceRef.current;
      if (!v?.ttsSupported || v.listening) return;
      if (!g.voice_auto_speak || g.voice_muted || !g.voice_tts_enabled) return;
      v.speak(text);
    };

    const handleEvent = (msg: any) => {
      const type = msg?.type;
      const data = msg?.data || {};
      if (type === 'controller') {
        if (data && data.state) setController(data as ControllerStatus);
        scheduleRefreshRef.current();
        return;
      }
      if (type === 'activity') {
        const entry = data as LogEntry;
        if (entry && entry.message) {
          setLogs((prev) => {
            if (entry.id && prev.some((l) => l.id === entry.id)) return prev;
            return [...prev.slice(-450), entry];
          });
          const g = generalRef.current || {};
          const mode = g.conversation_mode || 'building_companion';
          const text = entry.message;
          const important = entry.level === 'error' || entry.category === 'safety' || entry.category === 'stop' || /Emergency stop/i.test(text);
          if (important) {
            announce(text);
          } else if (mode !== 'quiet') {
            if (entry.category === 'approval' && /^Approval requested/i.test(text)) announce(text);
            else if (entry.category === 'progress' && /(Job completed|Phase complete)/i.test(text)) announce(text);
            else if (entry.category === 'pause' && /^Paused:/i.test(text)) announce(text);
            else if (entry.category === 'suggestion' && /^Latest suggestion:/i.test(text) && mode === 'conversational') announce(text);
          }
        }
        return;
      }
      if (type === 'focus_wait') {
        const seconds = Number(data.seconds) || 20;
        setFocusWait({ message: data.message || `Switch to Minecraft within ${seconds} seconds.`, until: Date.now() + seconds * 1000 });
        scheduleRefreshRef.current();
        return;
      }
      if (type === 'provider') {
        if (data.provider) setProvider(data.provider);
        scheduleRefreshRef.current();
        return;
      }
      if (type === 'logs_cleared') {
        void loadLogs();
        return;
      }
      if (type === 'hello' || type === 'pong' || type === 'presence') {
        scheduleRefreshRef.current();
        return;
      }
      scheduleRefreshRef.current();
    };

    const connect = () => {
      if (closed) return;
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      try {
        ws = new WebSocket(`${proto}://${window.location.host}/api/v1/ws`);
      } catch {
        reconnectTimer = window.setTimeout(connect, 2000);
        return;
      }
      wsRef.current = ws;
      ws.onopen = () => {
        if (closed) {
          try { ws?.close(); } catch { /* ignore */ }
          return;
        }
        attempt = 0;
        wsConnectedRef.current = true;
        setWsConnected(true);
        pingTimer = window.setInterval(() => {
          try {
            if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
          } catch { /* ignore */ }
        }, 25000);
      };
      ws.onmessage = (ev) => {
        try {
          handleEvent(JSON.parse(ev.data));
        } catch {
          /* ignore malformed event */
        }
      };
      ws.onclose = () => {
        wsConnectedRef.current = false;
        setWsConnected(false);
        if (pingTimer) window.clearInterval(pingTimer);
        pingTimer = null;
        if (!closed) {
          attempt += 1;
          reconnectTimer = window.setTimeout(connect, Math.min(8000, 900 * attempt));
        }
      };
      ws.onerror = () => {
        try { ws?.close(); } catch { /* ignore */ }
      };
    };
    connect();
    return () => {
      closed = true;
      if (pingTimer) window.clearInterval(pingTimer);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      wsConnectedRef.current = false;
      try { ws?.close(); } catch { /* ignore */ }
      wsRef.current = null;
    };
  }, [authed, loadLogs]);

  // ---- controller polling (also refreshes everything if the live link is down)
  useEffect(() => {
    if (!authed) return;
    const poll = async () => {
      try {
        const st = await get<ControllerStatus>('/controller/status');
        setController(st);
        if (!wsConnectedRef.current) scheduleRefreshRef.current();
      } catch (err: any) {
        if (err?.status === 401) return;
      }
    };
    const t = window.setInterval(poll, 2500);
    return () => window.clearInterval(t);
  }, [authed]);

  // ---- general settings updates (optimistic + debounced save)
  const onUpdateGeneral = useCallback(
    (patchObj: any, reload = false) => {
      if (!patchObj || reload) {
        refreshAll().catch((err) => setErrorBanner(err?.message || 'Refresh failed.'));
        return;
      }
      setGeneral((prev: any) => ({ ...prev, ...patchObj }));
      pendingGeneralRef.current = { ...pendingGeneralRef.current, ...patchObj };
      if (generalTimerRef.current) window.clearTimeout(generalTimerRef.current);
      generalTimerRef.current = window.setTimeout(async () => {
        const body = pendingGeneralRef.current;
        pendingGeneralRef.current = {};
        try {
          await patch('/settings', body);
        } catch (err: any) {
          setErrorBanner(err?.message || 'Could not save settings.');
        } finally {
          refreshAll().catch(() => {});
        }
      }, 320);
    },
    [refreshAll],
  );

  // ---- actions
  const selectProject = async (id: string) => {
    if (!id) return;
    setErrorBanner('');
    try {
      await refreshAll(id);
      setView('dashboard');
    } catch (err: any) {
      setErrorBanner(err?.message || 'Could not open project.');
    }
  };

  const generatePlan = async (pid?: string | null, openModal = true, blueprintBody: any = {}) => {
    const target = pid || projectIdRef.current;
    if (!target) return;
    setBusy('generate-plan');
    setErrorBanner('');
    try {
      await post(`/projects/${target}/blueprint/generate`, blueprintBody || {}, { timeoutMs: 0 });
      await refreshAll(target);
      toast('Blueprint and plan generated. Review the voxel preview and materials, then approve. Nothing runs yet.', 'success');
      if (openModal) setPlanModalOpen(true);
    } catch (err: any) {
      setErrorBanner(err?.message || 'Blueprint generation failed.');
      await refreshAll(target).catch(() => {});
    } finally {
      setBusy(null);
    }
  };

  const onCreated = async (pid: string, uploadError: string, blueprintBody: any = {}) => {
    await refreshAll(pid);
    if (uploadError) toast(`Project created, but reference upload failed: ${uploadError}`, 'warn');
    if (blueprintBody?.construction_mode === 'terrain') {
      setView('blueprint');
      toast('Project created. Capture the build location and survey the terrain, then generate the terrain-adaptive blueprint.', 'info');
      return;
    }
    setView('dashboard');
    await generatePlan(pid, true, blueprintBody || {});
  };

  const openBlueprintFor = async (pid: string) => {
    try {
      if (pid !== projectIdRef.current) await refreshAll(pid);
      setView('blueprint');
    } catch (err: any) {
      setErrorBanner(err?.message || 'Could not open blueprint.');
    }
  };

  const openPlanFor = async (pid: string) => {
    try {
      if (pid !== projectIdRef.current) await refreshAll(pid);
      setView('dashboard');
      const res = await get(`/projects/${pid}`);
      if (res?.plan) setPlanModalOpen(true);
      else toast('This project has no plan yet. Generate one from the dashboard.', 'warn');
    } catch (err: any) {
      setErrorBanner(err?.message || 'Could not open plan.');
    }
  };

  const openRecovery = (recovery: any) => setRecoveryModal(recovery);

  const openRecoveryByJob = async (jobId: string) => {
    try {
      const res = await get(`/jobs/${jobId}/recovery`);
      setRecoveryModal(res);
    } catch (err: any) {
      if (err?.code === 'checkpoint_missing') toast('No checkpoint exists for this job, so there is nothing to recover.', 'warn');
      else setErrorBanner(err?.message || 'Could not load recovery information.');
    }
  };

  const deleteProject = async (p: any) => {
    await del(`/projects/${p.id}`);
    toast(`Project “${p.name}” deleted.`, 'success');
    if (projectIdRef.current === p.id) await refreshAll(null);
    else await refreshAll();
  };

  const clearLogs = async (pid: string) => {
    if (!pid) return;
    await del(`/projects/${pid}/logs`);
    await loadLogs();
    await refreshAll();
  };

  const unpair = async () => {
    try {
      await post('/unpair', {});
    } catch {
      /* session may already be invalid */
    }
    setCsrfToken(null);
    window.dispatchEvent(new CustomEvent('mcb:unauthorized'));
  };

  // ---- render
  if (!authChecked) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="flex items-center gap-3 text-ink-300"><Hammer size={20} className="text-mcb-400" /><Spinner /> Checking local session…</div>
      </div>
    );
  }

  if (!authed) {
    return <AuthScreen onPaired={() => setAuthed(true)} />;
  }

  const pendingCount = detail?.pending_approvals?.length || 0;
  const activeJob = detail?.active_job || null;

  const renderView = () => {
    switch (view) {
      case 'dashboard':
        return (
          <Workspace
            detail={detail}
            controller={controller}
            provider={provider}
            voice={voice}
            wsConnected={wsConnected}
            app={appInfo}
            general={general}
            activeJob={activeJob}
            onRefreshAll={refreshAll}
            onOpenNewBuild={() => setView('new')}
            onOpenPlan={() => (detail?.plan ? setPlanModalOpen(true) : toast('Generate a plan first.', 'warn'))}
            onGeneratePlan={() => generatePlan()}
            onRefreshScreenshot={() => refreshAll()}
            onOpenRecovery={openRecovery}
            onOpenScreenshot={setShotModal}
            onToast={toast}
            onError={handleError}
            setBusy={setBusy}
            busy={busy}
          />
        );
      case 'blueprint':
        return (
          <BlueprintPage
            detail={detail}
            busy={busy}
            setBusy={setBusy}
            onRefreshAll={refreshAll}
            onToast={toast}
            onError={handleError}
            onOpenNewBuild={() => setView('new')}
            onOpenPlan={() => (detail?.plan ? setPlanModalOpen(true) : toast('Generate a blueprint first.', 'warn'))}
          />
        );
      case 'new':
        return <NewBuildPage onCreated={onCreated} onError={handleError} busy={busy} setBusy={setBusy} />;
      case 'projects':
        return <ProjectsPage projects={projects} activeProjectId={projectId} onOpen={selectProject} onDelete={deleteProject} onNew={() => setView('new')} onOpenPlanFor={openPlanFor} onOpenBlueprint={openBlueprintFor} />;
      case 'plans':
        return <PlansPage projects={projects} onOpenPlanFor={openPlanFor} onOpenProject={selectProject} onOpenBlueprint={openBlueprintFor} />;
      case 'jobs':
        return <JobsPage jobs={jobs} projects={projects} controller={controller} detail={detail} onOpenProject={selectProject} onOpenRecoveryJob={openRecoveryByJob} onOpenRecovery={openRecovery} />;
      case 'history':
        return <HistoryPage jobs={jobs} projects={projects} detail={detail} onOpenProject={selectProject} />;
      case 'providers':
        return <ProvidersPage provider={provider} onRefreshAll={refreshAll} onError={handleError} onToast={toast} setBusy={setBusy} busy={busy} />;
      case 'voice':
        return <VoiceSettingsPage settings={general} voice={voice} onUpdateGeneral={onUpdateGeneral} onError={handleError} />;
      case 'logs':
        return <LogsPage logs={logs} logsBusy={logsBusy} onRefreshLogs={loadLogs} detail={detail} project={detail?.project || null} onOpenRecovery={openRecovery} onOpenScreenshot={setShotModal} onClearLogs={clearLogs} onError={handleError} onToast={toast} />;
      case 'settings':
        return <SettingsPage app={appInfo} settings={general} controller={controller} onUpdateGeneral={onUpdateGeneral} onOpenCalibration={() => setCalibrationOpen(true)} onUnpair={unpair} onClearLogs={clearLogs} onError={handleError} onToast={toast} project={detail?.project || null} />;
      default:
        return null;
    }
  };

  const rightRail = (
    <RightRail
      detail={detail}
      controller={controller}
      provider={provider}
      app={appInfo}
      busy={busy}
      setBusy={setBusy}
      onRefreshAll={refreshAll}
      onOpenPlan={() => (detail?.plan ? setPlanModalOpen(true) : toast('Generate a plan first.', 'warn'))}
      onOpenRecovery={openRecovery}
      onOpenCalibration={() => setCalibrationOpen(true)}
      onError={handleError}
      onToast={toast}
    />
  );

  return (
    <div className="flex h-full min-h-0 overflow-hidden">
      <Sidebar view={view} onNavigate={setView} projects={projects} pendingCount={pendingCount} controller={controller} app={appInfo} mobileOpen={mobileMenu} onCloseMobile={() => setMobileMenu(false)} />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          view={view}
          projects={projects}
          projectId={projectId}
          onSelectProject={selectProject}
          onOpenMenu={() => setMobileMenu(true)}
          onOpenControls={() => setMobileControls(true)}
          wsConnected={wsConnected}
          controller={controller}
          provider={provider}
          app={appInfo}
          onNavigate={setView}
        />

        <div className="flex min-h-0 flex-1">
          <main className="min-w-0 flex-1 overflow-y-auto">
            <div className="mx-auto w-full max-w-[1500px] space-y-3 p-3 sm:p-4 lg:p-5">
              {!wsConnected && (
                <div className="flex items-center gap-2 rounded-lg border border-mcb-500/40 bg-mcb-500/10 px-3 py-2 text-xs text-mcb-100">
                  <span className="h-2 w-2 animate-blink rounded-full bg-mcb-400" />
                  Live link lost. The preview is not live and controls may be unavailable. Reconnecting automatically… The controller pauses automation if no browser reconnects within the grace period.
                </div>
              )}
              {errorBanner && <ErrorBanner message={errorBanner} onDismiss={() => setErrorBanner('')} />}
              <FocusWaitBanner focusWait={focusWait} onDismiss={() => setFocusWait(null)} />
              {renderView()}
            </div>
          </main>

          <aside className="hidden w-[352px] shrink-0 overflow-y-auto border-l border-ink-700/70 bg-ink-900/40 p-3 xl:block" aria-label="Build controls and approvals">
            {rightRail}
          </aside>
        </div>

        <BottomDock
          detail={detail}
          controller={controller}
          logs={logs}
          logsBusy={logsBusy}
          voice={voice}
          settings={general}
          onUpdateGeneral={onUpdateGeneral}
          onSendChat={sendChat}
          chatBusy={chatBusy}
          chatError={chatError}
          setChatError={setChatError}
          onRefreshAll={refreshAll}
          onRefreshLogs={loadLogs}
          onOpenCalibration={() => setCalibrationOpen(true)}
          onError={handleError}
          onToast={toast}
        />
      </div>

      {mobileControls && (
        <div className="fixed inset-0 z-50 flex justify-end xl:hidden">
          <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={() => setMobileControls(false)} />
          <aside className="relative z-10 h-full w-[370px] max-w-[94vw] overflow-y-auto border-l border-ink-700 bg-ink-900 p-3 shadow-2xl animate-rise">
            <div className="mb-3 flex items-center justify-between">
              <div><div className="kicker">Control rail</div><div className="font-display text-base font-semibold text-white">Controls & approvals</div></div>
              <button className="btn btn-ghost p-2" onClick={() => setMobileControls(false)} aria-label="Close controls"><X size={17} /></button>
            </div>
            {rightRail}
          </aside>
        </div>
      )}

      <PlanReviewModal open={planModalOpen && !!detail?.plan} detail={detail} busy={busy} setBusy={setBusy} onClose={() => setPlanModalOpen(false)} onRefreshAll={refreshAll} onError={handleError} onToast={toast} />
      <RecoveryModal open={!!recoveryModal} recovery={recoveryModal} busy={busy} setBusy={setBusy} onClose={() => setRecoveryModal(null)} onRefreshAll={refreshAll} onError={handleError} onToast={toast} />
      <CalibrationModal open={calibrationOpen} detail={detail} controller={controller} app={appInfo} onClose={() => setCalibrationOpen(false)} onRefreshAll={refreshAll} onToast={toast} />
      <ScreenshotModal shot={shotModal} onClose={() => setShotModal(null)} />

      <div className="pointer-events-none fixed right-3 top-16 z-[70] flex w-[min(360px,calc(100vw-24px))] flex-col gap-2">
        {toasts.map((t) => (
          <div key={t.id} className={`pointer-events-auto flex items-start gap-2 rounded-xl border px-3 py-2.5 text-xs leading-relaxed shadow-2xl backdrop-blur animate-rise ${t.tone === 'success' ? 'border-signal/40 bg-ink-850/95 text-ink-100' : t.tone === 'warn' ? 'border-warn/50 bg-ink-850/95 text-amber-50' : t.tone === 'error' ? 'border-mcb-500/50 bg-ink-850/95 text-mcb-50' : 'border-ink-600 bg-ink-850/95 text-ink-100'}`}>
            {t.tone === 'success' ? <CheckCircle2 size={15} className="mt-0.5 shrink-0 text-signal" /> : t.tone === 'warn' || t.tone === 'error' ? <AlertTriangle size={15} className={`mt-0.5 shrink-0 ${t.tone === 'error' ? 'text-mcb-400' : 'text-warn'}`} /> : <Info size={15} className="mt-0.5 shrink-0 text-sky-300" />}
            <div className="min-w-0 flex-1 break-words">{t.message}</div>
            <button className="rounded p-0.5 opacity-60 hover:opacity-100" onClick={() => setToasts((prev) => prev.filter((x) => x.id !== t.id))} aria-label="Dismiss notification"><X size={13} /></button>
          </div>
        ))}
      </div>
    </div>
  );
}
