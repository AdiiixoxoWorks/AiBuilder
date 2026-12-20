import React from 'react';
import { Cpu, Menu, MonitorPlay, Radio, SlidersHorizontal, Wifi, WifiOff } from 'lucide-react';
import { Badge, StatusDot } from '../ui';

const VIEW_TITLES: Record<string, { title: string; kicker: string }> = {
  dashboard: { title: 'Dashboard', kicker: 'Mission control' },
  blueprint: { title: 'Blueprint & Terrain', kicker: 'Voxel design, editing, materials & survey' },
  new: { title: 'New Build', kicker: 'Design brief & references' },
  projects: { title: 'Projects', kicker: 'Persistent builds' },
  plans: { title: 'Saved Plans', kicker: 'Review & approvals' },
  jobs: { title: 'Active Jobs', kicker: 'Queue & checkpoints' },
  history: { title: 'Build History', kicker: 'Completed & stopped runs' },
  providers: { title: 'AI Providers', kicker: 'Bring your own model' },
  voice: { title: 'Voice Settings', kicker: 'Speech input & output' },
  logs: { title: 'Logs & Checkpoints', kicker: 'Diagnostics & recovery' },
  settings: { title: 'Settings', kicker: 'Controller & safety' },
};

export function TopBar({
  view,
  projects,
  projectId,
  onSelectProject,
  onOpenMenu,
  onOpenControls,
  wsConnected,
  controller,
  provider,
  app,
  onNavigate,
}: {
  view: string;
  projects: any[];
  projectId: string | null;
  onSelectProject: (id: string) => void;
  onOpenMenu: () => void;
  onOpenControls: () => void;
  wsConnected: boolean;
  controller: any;
  provider: any;
  app: any;
  onNavigate: (view: string) => void;
}) {
  const meta = VIEW_TITLES[view] || { title: view, kicker: '' };
  const state = controller?.state || 'idle';
  return (
    <header className="sticky top-0 z-30 border-b border-ink-700/70 bg-ink-900/90 backdrop-blur-md">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2.5 sm:px-5">
        <button className="btn btn-ghost p-2 lg:hidden" onClick={onOpenMenu} aria-label="Open navigation menu">
          <Menu size={18} />
        </button>
        <div className="min-w-0">
          <div className="kicker hidden sm:block">{meta.kicker}</div>
          <h1 className="truncate font-display text-lg font-semibold leading-tight tracking-tight text-white">{meta.title}</h1>
        </div>

        <div className="ml-auto flex flex-wrap items-center justify-end gap-1.5">
          <div className="hidden items-center gap-1.5 rounded-lg border border-ink-700 bg-ink-850 px-2 py-1.5 md:flex">
            <MonitorPlay size={14} className="text-mcb-400" />
            <select
              aria-label="Active project"
              className="max-w-[200px] cursor-pointer bg-transparent text-xs font-medium text-ink-100 outline-none"
              value={projectId || ''}
              onChange={(e) => onSelectProject(e.target.value)}
            >
              {projects.length === 0 && <option value="">No projects yet</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id} className="bg-ink-850">
                  {p.name} · {p.mode === 'creative' ? 'Creative' : 'Survival'}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={() => onNavigate('providers')}
            className="hidden items-center gap-2 rounded-lg border border-ink-700 bg-ink-850 px-2.5 py-1.5 text-left transition hover:border-ink-600 sm:flex"
            title="Open AI provider settings"
          >
            <Cpu size={14} className="text-signal" />
            <span className="max-w-[190px] truncate">
              <span className="block font-mono text-[9px] uppercase tracking-wider text-ink-300">AI provider · {provider?.active_provider === 'mock' ? 'local rules' : provider?.is_external ? 'external' : 'local'}</span>
              <span className="block truncate text-[11px] font-medium text-ink-100">{provider?.active_label || '—'} · {provider?.active_model || '—'}</span>
            </span>
          </button>

          <Badge tone={state === 'running' ? 'green' : state === 'waiting_approval' || state === 'paused' ? 'amber' : state === 'stopped' ? 'red' : 'default'}>
            <StatusDot tone={state === 'running' ? 'ok' : state === 'waiting_approval' || state === 'paused' ? 'warn' : state === 'stopped' ? 'bad' : 'neutral'} pulse={state === 'running' || state === 'waiting_approval' || state === 'stopped'} />
            {state.replace(/_/g, ' ')}
          </Badge>

          <Badge tone={wsConnected ? 'green' : 'red'} className="hidden sm:inline-flex">
            {wsConnected ? <Wifi size={11} /> : <WifiOff size={11} />}
            {wsConnected ? 'Live link' : 'Link lost'}
          </Badge>

          {app?.simulated && (
            <Badge tone="amber" className="hidden xl:inline-flex">
              Simulated
            </Badge>
          )}

          <button className="btn btn-ghost p-2 xl:hidden" onClick={onOpenControls} aria-label="Open build controls">
            <SlidersHorizontal size={17} />
          </button>
        </div>
      </div>
      <div className="flex items-center gap-2 overflow-x-auto border-t border-ink-700/50 px-3 py-1.5 sm:hidden">
        <Radio size={12} className="text-ink-500" />
        <select
          aria-label="Active project"
          className="max-w-[200px] rounded border border-ink-700 bg-ink-850 px-1.5 py-1 text-xs text-ink-100"
          value={projectId || ''}
          onChange={(e) => onSelectProject(e.target.value)}
        >
          {projects.length === 0 && <option value="">No projects yet</option>}
          {projects.map((p) => (
            <option key={p.id} value={p.id} className="bg-ink-850">
              {p.name}
            </option>
          ))}
        </select>
        <Badge tone={wsConnected ? 'green' : 'red'}>{wsConnected ? 'Live' : 'Offline'}</Badge>
        {app?.simulated && <Badge tone="amber">Simulated backend</Badge>}
      </div>
    </header>
  );
}
