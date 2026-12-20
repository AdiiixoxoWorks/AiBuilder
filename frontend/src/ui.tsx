import React, { useEffect, useState } from 'react';
import { AlertTriangle, Check, Copy, Info, Loader2, ShieldAlert, X } from 'lucide-react';

export function Panel({
  title,
  kicker,
  icon,
  right,
  children,
  className = '',
  bodyClass = '',
  id,
}: {
  title?: React.ReactNode;
  kicker?: string;
  icon?: React.ReactNode;
  right?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClass?: string;
  id?: string;
}) {
  return (
    <section id={id} className={`panel overflow-hidden ${className}`}>
      {(title || right) && (
        <header className="panel-head">
          <div className="min-w-0">
            {kicker && <div className="kicker mb-0.5">{kicker}</div>}
            <h2 className="flex items-center gap-2 font-display text-sm font-semibold tracking-wide text-white">
              {icon}
              <span className="truncate">{title}</span>
            </h2>
          </div>
          {right && <div className="flex shrink-0 items-center gap-1.5">{right}</div>}
        </header>
      )}
      <div className={bodyClass}>{children}</div>
    </section>
  );
}

export function StatusDot({ tone = 'neutral', pulse = false, className = '' }: { tone?: 'ok' | 'warn' | 'bad' | 'neutral' | 'signal' | 'busy'; pulse?: boolean; className?: string }) {
  const colors: Record<string, string> = {
    ok: 'bg-signal shadow-[0_0_10px_rgba(94,234,212,0.7)]',
    signal: 'bg-signal',
    warn: 'bg-warn',
    bad: 'bg-mcb-500 shadow-[0_0_10px_rgba(255,53,71,0.8)]',
    busy: 'bg-mcb-400',
    neutral: 'bg-ink-500',
  };
  return <span className={`inline-block h-2 w-2 shrink-0 rounded-full ${colors[tone]} ${pulse ? 'animate-blink' : ''} ${className}`} />;
}

export function Badge({ children, tone = 'default', className = '' }: { children: React.ReactNode; tone?: 'default' | 'red' | 'green' | 'amber' | 'muted' | 'cyan'; className?: string }) {
  const tones: Record<string, string> = {
    default: 'border-ink-600 bg-ink-800 text-ink-200',
    muted: 'border-ink-700 bg-ink-850 text-ink-300',
    red: 'border-mcb-500/40 bg-mcb-500/10 text-mcb-300',
    green: 'border-signal/30 bg-signal/10 text-signal',
    amber: 'border-warn/40 bg-warn/10 text-warn',
    cyan: 'border-sky-400/30 bg-sky-400/10 text-sky-300',
  };
  return <span className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider ${tones[tone]} ${className}`}>{children}</span>;
}

export function StateBadge({ state }: { state?: string }) {
  const map: Record<string, { label: string; tone: any; pulse?: boolean }> = {
    idle: { label: 'Idle', tone: 'default' },
    running: { label: 'Running', tone: 'green', pulse: true },
    waiting_approval: { label: 'Needs approval', tone: 'amber', pulse: true },
    paused: { label: 'Paused', tone: 'amber' },
    stopped: { label: 'Emergency stop', tone: 'red', pulse: true },
    completed: { label: 'Completed', tone: 'green' },
    interrupted: { label: 'Interrupted', tone: 'red' },
    queued: { label: 'Queued', tone: 'default' },
  };
  const item = map[state || ''] || { label: state || 'Unknown', tone: 'default' as const };
  return (
    <Badge tone={item.tone}>
      <StatusDot tone={item.tone === 'amber' ? 'warn' : item.tone === 'red' ? 'bad' : item.tone === 'green' ? 'ok' : 'neutral'} pulse={item.pulse} />
      {item.label}
    </Badge>
  );
}

export function RiskBadge({ level }: { level?: string }) {
  const map: Record<string, any> = { low: 'green', medium: 'amber', high: 'red' };
  return <Badge tone={map[level || 'medium'] || 'amber'}>{level || 'medium'} risk</Badge>;
}

export function ErrorBanner({ message, onDismiss, tone = 'error' }: { message: string; onDismiss?: () => void; tone?: 'error' | 'warn' | 'info' }) {
  if (!message) return null;
  const styles = {
    error: 'border-mcb-500/40 bg-mcb-500/10 text-mcb-100',
    warn: 'border-warn/40 bg-warn/10 text-amber-100',
    info: 'border-sky-400/30 bg-sky-400/10 text-sky-100',
  };
  const Icon = tone === 'error' ? ShieldAlert : tone === 'warn' ? AlertTriangle : Info;
  return (
    <div className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-sm ${styles[tone]}`} role={tone === 'error' ? 'alert' : 'status'}>
      <Icon size={16} className="mt-0.5 shrink-0" />
      <div className="min-w-0 flex-1 break-words">{message}</div>
      {onDismiss && (
        <button className="rounded p-0.5 opacity-70 hover:opacity-100" onClick={onDismiss} aria-label="Dismiss message">
          <X size={14} />
        </button>
      )}
    </div>
  );
}

export function EmptyState({ icon, title, text, action }: { icon?: React.ReactNode; title: string; text?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-ink-700 px-6 py-8 text-center">
      {icon && <div className="text-ink-500">{icon}</div>}
      <div className="font-display text-sm font-semibold text-ink-100">{title}</div>
      {text && <div className="max-w-sm text-xs leading-relaxed text-ink-300">{text}</div>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  kicker,
  subtitle,
  children,
  footer,
  wide = false,
}: {
  open: boolean;
  onClose: () => void;
  title: React.ReactNode;
  kicker?: string;
  subtitle?: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 backdrop-blur-sm sm:items-center sm:p-6" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`flex max-h-[92vh] w-full flex-col overflow-hidden rounded-t-2xl border border-ink-600 bg-ink-850 shadow-2xl animate-rise sm:rounded-2xl ${wide ? 'sm:max-w-4xl' : 'sm:max-w-2xl'}`}>
        <div className="stripe-bar h-1 w-full shrink-0" />
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-ink-700 px-5 py-3.5">
          <div className="min-w-0">
            {kicker && <div className="kicker mb-0.5">{kicker}</div>}
            <h2 className="font-display text-lg font-semibold text-white">{title}</h2>
            {subtitle && <div className="mt-1 text-xs leading-relaxed text-ink-300">{subtitle}</div>}
          </div>
          <button className="btn-icon rounded-lg p-1.5 text-ink-300 hover:bg-ink-700 hover:text-white" onClick={onClose} aria-label="Close dialog">
            <X size={18} />
          </button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-ink-700 bg-ink-900/60 px-5 py-3">{footer}</footer>}
      </div>
    </div>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled = false,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: React.ReactNode;
  description?: React.ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={`flex items-start gap-3 ${disabled ? 'opacity-50' : 'cursor-pointer'}`}>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition ${checked ? 'border-mcb-500/70 bg-mcb-500/80' : 'border-ink-600 bg-ink-800'}`}
      >
        <span className={`absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white transition-all ${checked ? 'left-[18px]' : 'left-0.5'}`} />
      </button>
      <span className="min-w-0">
        <span className="block text-sm font-medium text-ink-100">{label}</span>
        {description && <span className="mt-0.5 block text-xs leading-relaxed text-ink-300">{description}</span>}
      </span>
    </label>
  );
}

export function CopyButton({ text, label = 'Copy', className = 'btn btn-sm btn-ghost' }: { text: string; label?: string; className?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className={className}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1400);
        } catch {
          setCopied(false);
        }
      }}
      title="Copy to clipboard"
    >
      {copied ? <Check size={13} /> : <Copy size={13} />}
      {copied ? 'Copied' : label}
    </button>
  );
}

export function Spinner({ size = 14, className = '' }: { size?: number; className?: string }) {
  return <Loader2 size={size} className={`animate-spin ${className}`} />;
}

export function KV({ k, children, className = '' }: { k: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={`flex items-start justify-between gap-3 py-1.5 ${className}`}>
      <span className="label pt-0.5">{k}</span>
      <span className="min-w-0 text-right text-xs text-ink-100">{children}</span>
    </div>
  );
}

export function Th({ children, className = '' }: { children?: React.ReactNode; className?: string }) {
  return <th className={`whitespace-nowrap px-2.5 py-2 text-left font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-300 ${className}`}>{children}</th>;
}

export function Td({ children, className = '' }: { children?: React.ReactNode; className?: string }) {
  return <td className={`px-2.5 py-2 align-top text-xs text-ink-100 ${className}`}>{children}</td>;
}

/** Render observation values that may be plain text or {status, note} objects. */
export function obsText(v: any): string {
  if (v === null || v === undefined || v === '') return 'Unknown';
  if (typeof v === 'object') return String(v.status ?? v.note ?? JSON.stringify(v));
  return String(v);
}
