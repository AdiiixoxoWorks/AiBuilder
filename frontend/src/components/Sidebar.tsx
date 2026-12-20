import React from 'react';
import {
  Activity,
  Box,
  Cpu,
  FileText,
  Folder,
  Hammer,
  History,
  LayoutDashboard,
  Mic,
  Plus,
  ScrollText,
  Settings,
  Shield,
  X,
} from 'lucide-react';
import { Badge, StateBadge, StatusDot } from '../ui';

export interface NavItem {
  id: string;
  label: string;
  icon: React.ReactNode;
}

export const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: 'Build',
    items: [
      { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard size={15} /> },
      { id: 'blueprint', label: 'Blueprint & Terrain', icon: <Box size={15} /> },
      { id: 'new', label: 'New Build', icon: <Plus size={15} /> },
      { id: 'projects', label: 'Projects', icon: <Folder size={15} /> },
      { id: 'plans', label: 'Saved Plans', icon: <FileText size={15} /> },
    ],
  },
  {
    title: 'Run',
    items: [
      { id: 'jobs', label: 'Active Jobs', icon: <Activity size={15} /> },
      { id: 'history', label: 'Build History', icon: <History size={15} /> },
    ],
  },
  {
    title: 'System',
    items: [
      { id: 'providers', label: 'AI Providers', icon: <Cpu size={15} /> },
      { id: 'voice', label: 'Voice Settings', icon: <Mic size={15} /> },
      { id: 'logs', label: 'Logs & Checkpoints', icon: <ScrollText size={15} /> },
      { id: 'settings', label: 'Settings', icon: <Settings size={15} /> },
    ],
  },
];

export function Sidebar({
  view,
  onNavigate,
  projects,
  pendingCount,
  controller,
  app,
  mobileOpen,
  onCloseMobile,
}: {
  view: string;
  onNavigate: (view: string) => void;
  projects: any[];
  pendingCount: number;
  controller: any;
  app: any;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}) {
  const body = (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2.5 px-4 pb-4 pt-5">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-mcb-500/50 bg-mcb-500/10 shadow-glow">
          <Hammer size={18} className="text-mcb-400" />
        </div>
        <div className="min-w-0">
          <div className="truncate font-display text-[15px] font-bold leading-tight text-white">Minecraft Builder</div>
          <div className="font-mono text-[10px] font-semibold uppercase tracking-[0.24em] text-mcb-400">AI Workstation</div>
        </div>
        <button className="btn btn-ghost ml-auto p-1.5 lg:hidden" onClick={onCloseMobile} aria-label="Close menu">
          <X size={16} />
        </button>
      </div>

      <div className="mx-4 mb-4 overflow-hidden rounded-lg border border-ink-700/80 bg-ink-900/70">
        <div className="flex items-center justify-between px-3 py-2">
          <span className="label">Controller</span>
          <StateBadge state={controller?.state || 'idle'} />
        </div>
        <div className="border-t border-ink-700/70 px-3 py-2 text-[11px] text-ink-300">
          <div className="flex items-center justify-between gap-2">
            <span>Owner</span>
            <span className="font-mono text-[10px] uppercase tracking-wider text-ink-100">{controller?.owner === 'ai' ? 'AI' : 'User'}</span>
          </div>
          <div className="mt-1 flex items-center justify-between gap-2">
            <span>Minecraft</span>
            <span className={`inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider ${controller?.game_focused ? 'text-signal' : 'text-ink-300'}`}>
              <StatusDot tone={controller?.game_focused ? 'ok' : 'neutral'} />
              {controller?.game_focused ? 'Focused' : controller?.foreground_app?.is_game === false ? 'Not focused' : 'Unknown'}
            </span>
          </div>
        </div>
      </div>

      <nav className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 pb-4">
        {NAV_GROUPS.map((group) => (
          <div key={group.title}>
            <div className="label mb-1.5 px-3">{group.title}</div>
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const active = view === item.id;
                return (
                  <button key={item.id} className={`nav-item ${active ? 'nav-item-active' : ''}`} onClick={() => { onNavigate(item.id); onCloseMobile(); }} aria-current={active ? 'page' : undefined}>
                    <span className={active ? 'text-mcb-400' : ''}>{item.icon}</span>
                    <span className="flex-1 truncate">{item.label}</span>
                    {item.id === 'projects' && projects.length > 0 && <span className="font-mono text-[10px] text-ink-500">{projects.length}</span>}
                    {item.id === 'dashboard' && pendingCount > 0 && <span className="rounded-full bg-mcb-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-mcb-300">{pendingCount}</span>}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="border-t border-ink-700/70 px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1.5 text-[11px] text-ink-300">
            <Shield size={13} className="text-signal" /> GUI-only · loopback
          </span>
          <span className="font-mono text-[10px] text-ink-500">v{app?.version || '1.0.0'}</span>
        </div>
        {app?.simulated && (
          <div className="mt-2 flex items-center gap-1.5 rounded-md border border-warn/40 bg-warn/10 px-2 py-1.5 text-[10px] font-medium leading-snug text-amber-100">
            <StatusDot tone="warn" pulse />
            Simulated backend — no real Minecraft input
          </div>
        )}
        {app && !app.simulated && app.backend === 'macos' && (
          <div className="mt-2">
            <Badge tone="green">macOS GUI backend</Badge>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden w-[232px] shrink-0 border-r border-ink-700/70 bg-ink-850/70 lg:block">{body}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={onCloseMobile} />
          <aside className="relative z-10 h-full w-[270px] border-r border-ink-700 bg-ink-850 shadow-2xl animate-rise">{body}</aside>
        </div>
      )}
    </>
  );
}
