import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDownToLine,
  Camera,
  Check,
  ChevronDown,
  ChevronUp,
  CircleStop,
  ClipboardCopy,
  Crosshair,
  Download,
  Eye,
  Info,
  MessageSquare,
  Mic,
  Package,
  Pause,
  Play,
  RefreshCw,
  Send,
  Sparkles,
  Square,
  Terminal,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { downloadLogs, formatTime, patch, post, screenshotUrl } from '../api';
import { Badge, CopyButton, EmptyState, ErrorBanner, Modal, Panel, Spinner, StatusDot, Th, Td, Toggle } from '../ui';

const EXAMPLE_COMMANDS = [
  "Explain what you're about to do",
  'Show me what has been completed',
  'Suggest improvements',
  'Show the materials I still need',
  'Pause and wait',
  'Resume the approved plan',
  "Don't touch existing buildings",
];

const LEVEL_STYLE: Record<string, string> = {
  debug: 'text-ink-500',
  info: 'text-sky-300',
  success: 'text-signal',
  warn: 'text-warn',
  error: 'text-mcb-300',
};

function PttButton({ voice, onTranscriptHint }: { voice: any; onTranscriptHint?: string }) {
  const listening = voice.listening;
  const supported = voice.sttSupported;
  return (
    <div className="flex flex-col items-center gap-1.5">
      <button
        type="button"
        onClick={() => {
          if (listening) voice.stopListening();
          else voice.startListening();
        }}
        disabled={!supported}
        className={`relative flex h-16 w-16 items-center justify-center rounded-full border-2 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-mcb-300 disabled:opacity-40 ${
          listening ? 'animate-pulseRing border-mcb-400 bg-mcb-500 text-white' : 'border-ink-500 bg-ink-800 text-ink-100 hover:border-mcb-400 hover:text-white'
        }`}
        aria-label={listening ? 'Stop talking and send transcript' : 'Press to talk'}
        title={supported ? 'Press to talk. Press again to stop and send the transcript.' : 'Speech recognition is not supported in this browser.'}
      >
        <Mic size={24} />
      </button>
      <span className={`font-mono text-[10px] font-semibold uppercase tracking-wider ${listening ? 'text-mcb-300' : 'text-ink-300'}`}>
        {!supported ? 'Mic unsupported' : listening ? 'Listening — press to send' : 'Press to talk'}
      </span>
      {onTranscriptHint && <span className="max-w-[140px] text-center text-[10px] leading-tight text-ink-500">{onTranscriptHint}</span>}
    </div>
  );
}

function ChatPanel({ detail, voice, onSendChat, chatBusy, chatError, setChatError }: any) {
  const [input, setInput] = useState('');
  const listRef = useRef<HTMLDivElement | null>(null);
  const messages = detail?.chat || [];
  const project = detail?.project;

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
  }, [messages.length, voice.listening, voice.transcript]);

  const send = async (text?: string, source: 'text' | 'voice' = 'text') => {
    const value = (text ?? input).trim();
    if (!value || chatBusy) return;
    setChatError?.('');
    if (text === undefined) setInput('');
    await onSendChat(value, source, null);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div ref={listRef} className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-3 py-3 sm:px-4">
        {messages.length === 0 && (
          <div className="mx-auto max-w-xl py-4 text-center">
            <div className="mx-auto mb-2 flex h-9 w-9 items-center justify-center rounded-lg border border-mcb-500/40 bg-mcb-500/10"><Sparkles size={17} className="text-mcb-400" /></div>
            <div className="font-display text-sm font-semibold text-white">Talk to your building companion</div>
            <div className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-ink-300">
              Chat and voice share the same project state as plans, approvals and jobs. Commands can revise plans, pause or stop building, explain actions and report progress. Chat can never approve a restricted action or run system commands.
            </div>
            <div className="mt-3 flex flex-wrap justify-center gap-1.5">
              {EXAMPLE_COMMANDS.map((cmd) => (
                <button key={cmd} className="rounded-full border border-ink-600 bg-ink-800/70 px-2.5 py-1 text-[11px] text-ink-200 transition hover:border-mcb-500/60 hover:text-white" onClick={() => send(cmd)} disabled={chatBusy}>
                  {cmd}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m: any) => {
          const isUser = m.role === 'user';
          const meta = m.meta || {};
          return (
            <div key={m.id || `${m.ts}-${m.content?.slice(0, 12)}`} className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
              <div className={`max-w-[86%] rounded-xl border px-3 py-2 text-[13px] leading-relaxed animate-rise sm:max-w-[76%] ${isUser ? 'border-mcb-500/30 bg-mcb-500/10 text-ink-100' : 'border-ink-700 bg-ink-900/80 text-ink-100'}`}>
                <div className="mb-1 flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[9px] font-semibold uppercase tracking-wider text-ink-300">{isUser ? `You · ${meta.source === 'voice' ? 'voice' : 'text'}` : 'Builder AI'}</span>
                  {!isUser && meta.provider_label && <Badge tone={meta.llm ? 'cyan' : 'muted'}>{meta.llm ? 'model' : 'local rules'}</Badge>}
                  {!isUser && meta.intent && <Badge tone="muted">{String(meta.intent).replace(/_/g, ' ')}</Badge>}
                  {meta.source === 'voice' && meta.confidence !== undefined && meta.confidence !== null && <Badge tone="muted">confidence {Math.round(Number(meta.confidence) * 100)}%</Badge>}
                  <span className="font-mono text-[9px] text-ink-500">{formatTime(m.created_at || m.ts)}</span>
                </div>
                <div className="whitespace-pre-wrap break-words">{m.content}</div>
                {!isUser && meta.needs_approval && <div className="mt-1.5 text-[10px] text-warn">This action needs approval in the approval card. Chat cannot approve it.</div>}
              </div>
            </div>
          );
        })}
        {voice.listening && (
          <div className="flex justify-end">
            <div className="max-w-[86%] rounded-xl border border-mcb-500/50 bg-mcb-500/10 px-3 py-2 text-[13px] text-ink-100">
              <div className="mb-1 flex items-center gap-1.5 font-mono text-[9px] font-semibold uppercase tracking-wider text-mcb-300"><StatusDot tone="bad" pulse /> Recording…</div>
              <div>{voice.transcript || 'Speak now. The transcript appears here before it is sent.'}</div>
            </div>
          </div>
        )}
        {chatBusy && (
          <div className="flex justify-start"><div className="flex items-center gap-2 rounded-xl border border-ink-700 bg-ink-900/80 px-3 py-2 text-xs text-ink-300"><Spinner /> Builder AI is thinking…</div></div>
        )}
      </div>

      {voice.listening && (
        <div className="flex flex-wrap items-center gap-2 border-t border-mcb-500/30 bg-mcb-500/5 px-3 py-2 sm:px-4">
          <StatusDot tone="bad" pulse />
          <span className="font-mono text-[10px] font-semibold uppercase tracking-wider text-mcb-300">Recording</span>
          <span className="min-w-0 flex-1 truncate text-xs text-ink-100">{voice.transcript || 'Listening…'}</span>
          <button className="btn btn-sm" onClick={voice.stopListening}>Stop & send</button>
          <button className="btn btn-sm btn-ghost" onClick={voice.cancelListening}><X size={12} /> Cancel</button>
        </div>
      )}
      {voice.voiceError && (
        <div className="px-3 pt-2 sm:px-4"><ErrorBanner message={voice.voiceError} tone="warn" onDismiss={() => voice.setVoiceError('')} /></div>
      )}
      {chatError && (
        <div className="px-3 pt-2 sm:px-4"><ErrorBanner message={chatError} onDismiss={() => setChatError?.('')} /></div>
      )}

      <div className="flex items-end gap-2 border-t border-ink-700/70 px-3 py-2.5 sm:px-4">
        <textarea
          className="textarea min-h-[42px] flex-1 py-2 text-sm"
          rows={1}
          placeholder={project ? `Ask about ${project.name}, or say “pause and wait”…` : 'Select or create a project first…'}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
          disabled={!project || chatBusy}
          aria-label="Chat message"
        />
        <PttButton voice={voice} />
        <button className="btn btn-primary h-[42px]" onClick={() => send()} disabled={!input.trim() || chatBusy || !project} aria-label="Send message">
          {chatBusy ? <Spinner /> : <Send size={15} />} <span className="hidden sm:inline">Send</span>
        </button>
      </div>
    </div>
  );
}

function VoicePanel({ voice, settings, onUpdateGeneral, project, onSendChat, chatBusy, chatError, setChatError }: any) {
  const continuous = !!settings?.continuous_listening;
  const speechLang = settings?.speech_lang || 'en-US';
  const [typed, setTyped] = useState('');
  const sendTyped = async () => {
    const value = typed.trim();
    if (!value || chatBusy || !project) return;
    setChatError?.('');
    setTyped('');
    await onSendChat?.(value, 'text', null);
  };
  return (
    <div className="grid gap-3 p-3 sm:p-4 lg:grid-cols-[220px_minmax(0,1fr)_minmax(0,1fr)]">
      <div className="flex flex-col items-center justify-center gap-3 rounded-xl border border-ink-700 bg-ink-900/50 p-4 text-center">
        <PttButton voice={voice} onTranscriptHint={voice.sttSupported ? 'Speech is sent to the same project-aware chat.' : 'Use Chrome or Edge, or type instead.'} />
        <div className="flex flex-wrap justify-center gap-1.5">
          {voice.listening && <button className="btn btn-sm" onClick={voice.stopListening}>Stop & send</button>}
          {voice.listening && <button className="btn btn-sm btn-ghost" onClick={voice.cancelListening}>Cancel recording</button>}
        </div>
        <div className="w-full rounded-lg border border-ink-700 bg-ink-850 px-2.5 py-2 text-left">
          <div className="label mb-1">Transcription</div>
          <div className="min-h-[38px] text-xs leading-relaxed text-ink-100">{voice.transcript || (voice.listening ? 'Listening…' : 'Nothing recorded yet.')}</div>
          {voice.interim && <div className="mt-1 text-[10px] text-ink-400">Interim: {voice.interim}</div>}
        </div>
        <div className="w-full rounded-lg border border-ink-700 bg-ink-900/60 p-2.5 text-left">
          <label htmlFor="dock-typed-prompt" className="label mb-1.5 block">Type a prompt instead</label>
          <div className="flex items-end gap-1.5">
            <textarea
              id="dock-typed-prompt"
              className="textarea min-h-[38px] flex-1 py-1.5 text-xs"
              rows={1}
              placeholder={project ? `Type a command for ${project.name}…` : 'Select or create a project first…'}
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  void sendTyped();
                }
              }}
              disabled={!project || chatBusy}
              aria-label="Typed prompt"
            />
            <button className="btn btn-primary h-[38px] px-2.5" onClick={() => void sendTyped()} disabled={!typed.trim() || chatBusy || !project} aria-label="Send typed prompt" title="Send typed prompt">
              {chatBusy ? <Spinner /> : <Send size={14} />}
            </button>
          </div>
          <div className="mt-1 text-[10px] leading-relaxed text-ink-500">Typed prompts use the same project-aware chat as voice. No microphone is needed. Chat can never approve a restricted action.</div>
        </div>
        {chatError && <div className="w-full"><ErrorBanner message={chatError} tone="warn" onDismiss={() => setChatError?.('')} /></div>}
        <div className="flex flex-wrap items-center justify-center gap-1.5 text-[10px]">
          <Badge tone={voice.sttSupported ? 'green' : 'red'}>STT {voice.sttSupported ? 'available' : 'unsupported'}</Badge>
          <Badge tone={voice.ttsSupported ? 'green' : 'red'}>TTS {voice.ttsSupported ? 'available' : 'unsupported'}</Badge>
          <Badge tone={voice.permission === 'denied' ? 'red' : voice.permission === 'granted' ? 'green' : 'muted'}>Mic {voice.permission}</Badge>
        </div>
        <div className="flex flex-wrap justify-center gap-1.5">
          <button className={`btn btn-sm ${voice.speaking ? 'btn-danger' : ''}`} onClick={voice.stopSpeaking} disabled={!voice.speaking} title="Cancels audio playback only. It does not pause or stop automation.">
            <VolumeX size={13} /> Stop Speaking
          </button>
          <button className="btn btn-sm" onClick={() => voice.speak('Voice output is ready. I will never approve actions by voice; use the approval buttons.')} disabled={!voice.ttsSupported}>Test voice</button>
        </div>
        <div className="text-[10px] leading-relaxed text-ink-500">Stop Speaking cancels audio only. Pause releases inputs and stops new actions. STOP (web or hotkey) latches automation off.</div>
      </div>

      <div className="space-y-3 rounded-xl border border-ink-700 bg-ink-900/50 p-3.5">
        <div className="label">Input & speech behavior</div>
        <Toggle checked={continuous} onChange={(v) => onUpdateGeneral?.({ continuous_listening: v })} label="Continuous listening" description="Automatically listens again after each phrase. Off by default. Recommended only with headphones." disabled={!voice.sttSupported} />
        <div>
          <label className="label mb-1 block" htmlFor="dock-speech-lang">Speech language</label>
          <input id="dock-speech-lang" className="input py-1.5 text-xs" value={speechLang} onChange={(e) => onUpdateGeneral?.({ speech_lang: e.target.value })} placeholder="en-US" />
        </div>
        <div className="rounded-lg border border-ink-700 bg-ink-850 px-2.5 py-2 text-[11px] leading-relaxed text-ink-300">
          The browser handles speech recognition and speech synthesis. Depending on your browser, speech recognition may use an online speech service. No separate paid voice provider is configured. No audio is stored by this app; only the transcript is kept in the chat log.
          {voice.permission === 'denied' && <div className="mt-1 text-mcb-300">Microphone permission is denied. Allow it in the browser site settings for this local page.</div>}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <button className={`btn btn-sm ${settings?.voice_muted ? 'border-mcb-500/50 text-mcb-200' : ''}`} onClick={() => onUpdateGeneral?.({ voice_muted: !settings?.voice_muted })}>
            {settings?.voice_muted ? <VolumeX size={13} /> : <Volume2 size={13} />} {settings?.voice_muted ? 'Unmute voice' : 'Mute voice'}
          </button>
          <Badge tone={voice.speaking ? 'red' : 'muted'}>{voice.speaking ? 'Speaking…' : 'Not speaking'}</Badge>
          {project && <span className="text-[10px] text-ink-500">Context: {project.name}</span>}
        </div>
      </div>

      <div className="space-y-2.5 rounded-xl border border-ink-700 bg-ink-900/50 p-3.5">
        <div className="label">Voice output</div>
        <Toggle checked={!!settings?.voice_tts_enabled} onChange={(v) => onUpdateGeneral?.({ voice_tts_enabled: v })} label="Enable spoken responses" description="Uses the browser's real text-to-speech engine." disabled={!voice.ttsSupported} />
        <Toggle checked={!!settings?.voice_auto_speak} onChange={(v) => onUpdateGeneral?.({ voice_auto_speak: v })} label="Speak chat replies and announcements" description="Stale announcements are cancelled before new ones. Stop Speaking interrupts audio only." disabled={!voice.ttsSupported} />
        <div>
          <label className="label mb-1 block" htmlFor="dock-voice-select">Voice</label>
          <select id="dock-voice-select" className="select py-1.5 text-xs" value={settings?.voice_name || ''} onChange={(e) => onUpdateGeneral?.({ voice_name: e.target.value })}>
            <option value="">System default for language</option>
            {voice.voices.map((v: SpeechSynthesisVoice) => <option key={v.name} value={v.name}>{v.name} ({v.lang})</option>)}
          </select>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="label mb-1 block" htmlFor="dock-rate">Rate · {Number(settings?.voice_rate ?? 1).toFixed(2)}</label>
            <input id="dock-rate" type="range" min="0.5" max="2" step="0.05" value={settings?.voice_rate ?? 1} onChange={(e) => onUpdateGeneral?.({ voice_rate: Number(e.target.value) })} className="w-full accent-mcb-500" />
          </div>
          <div>
            <label className="label mb-1 block" htmlFor="dock-volume">Volume · {Math.round(Number(settings?.voice_volume ?? 1) * 100)}%</label>
            <input id="dock-volume" type="range" min="0" max="1" step="0.05" value={settings?.voice_volume ?? 1} onChange={(e) => onUpdateGeneral?.({ voice_volume: Number(e.target.value) })} className="w-full accent-mcb-500" />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="label mb-1 block" htmlFor="dock-pitch">Pitch · {Number(settings?.voice_pitch ?? 1).toFixed(2)}</label>
            <input id="dock-pitch" type="range" min="0.5" max="2" step="0.05" value={settings?.voice_pitch ?? 1} onChange={(e) => onUpdateGeneral?.({ voice_pitch: Number(e.target.value) })} className="w-full accent-mcb-500" />
          </div>
          <div>
            <label className="label mb-1 block" htmlFor="dock-length">Spoken length</label>
            <select id="dock-length" className="select py-1.5 text-xs" value={settings?.spoken_length || 'normal'} onChange={(e) => onUpdateGeneral?.({ spoken_length: e.target.value })}>
              <option value="short">Short (key points)</option>
              <option value="normal">Normal</option>
              <option value="detailed">Detailed</option>
            </select>
          </div>
        </div>
        <div className="text-[10px] leading-relaxed text-ink-500">Voice input asks you to clarify when confidence is low before any consequential step. Voice can never approve a restricted action.</div>
      </div>
    </div>
  );
}

function ActivityPanel({ logs, projectId, projectName, logsBusy, onRefreshLogs }: any) {
  const [level, setLevel] = useState('all');
  const [category, setCategory] = useState('all');
  const [search, setSearch] = useState('');
  const [follow, setFollow] = useState(true);
  const [copied, setCopied] = useState(false);
  const boxRef = useRef<HTMLDivElement | null>(null);

  const categories = useMemo(() => Array.from(new Set<string>((logs || []).map((l: any) => String(l.category || 'general')))).sort(), [logs]);
  const filtered = useMemo(() => {
    return (logs || [])
      .filter((l: any) => (projectId ? l.project_id === projectId || !l.project_id : true))
      .filter((l: any) => level === 'all' || l.level === level)
      .filter((l: any) => category === 'all' || l.category === category)
      .filter((l: any) => !search.trim() || l.message.toLowerCase().includes(search.trim().toLowerCase()));
  }, [logs, projectId, level, category, search]);

  useEffect(() => {
    if (follow && boxRef.current) boxRef.current.scrollTop = boxRef.current.scrollHeight;
  }, [filtered.length, follow]);

  const copyVisible = async () => {
    try {
      await navigator.clipboard.writeText(filtered.map((l: any) => `${l.ts} [${l.level.toUpperCase()}] [${l.category}] ${l.message}`).join('\n'));
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-ink-700/60 px-3 py-2 sm:px-4">
        <select className="select w-auto py-1 text-xs" value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Filter log level">
          <option value="all">All levels</option>
          <option value="info">Info</option>
          <option value="success">Success</option>
          <option value="warn">Warning</option>
          <option value="error">Error</option>
        </select>
        <select className="select w-auto py-1 text-xs" value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter category">
          <option value="all">All categories</option>
          {categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <input className="input w-36 py-1 text-xs sm:w-52" placeholder="Search activity…" value={search} onChange={(e) => setSearch(e.target.value)} aria-label="Search activity" />
        <label className="flex items-center gap-1.5 text-[11px] text-ink-300"><input type="checkbox" className="accent-mcb-500" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow</label>
        <span className="ml-auto flex items-center gap-1.5">
          <button className="btn btn-sm btn-ghost" onClick={copyVisible}><ClipboardCopy size={12} /> {copied ? 'Copied' : 'Copy'}</button>
          <button className="btn btn-sm btn-ghost" onClick={() => downloadLogs(projectId, 'txt').catch(() => {})} title="Export timestamped text log"><Download size={12} /> .txt</button>
          <button className="btn btn-sm btn-ghost" onClick={() => downloadLogs(projectId, 'ndjson').catch(() => {})} title="Export NDJSON log"><Download size={12} /> .ndjson</button>
          <button className="btn btn-sm btn-ghost" onClick={onRefreshLogs} disabled={logsBusy} title="Reload log entries"><RefreshCw size={12} className={logsBusy ? 'animate-spin' : ''} /></button>
        </span>
      </div>
      <div ref={boxRef} className="min-h-0 flex-1 overflow-y-auto bg-[#08090c] px-3 py-2 font-mono text-[11px] leading-relaxed sm:px-4">
        {filtered.length === 0 ? (
          <div className="py-8 text-center font-sans text-xs text-ink-400">No activity entries match. Commands, AI replies, approvals, inputs, verification results, safety events and checkpoints appear here. Credentials are never logged.</div>
        ) : (
          filtered.map((l: any, idx: number) => (
            <div key={l.id ?? `${l.ts}-${idx}`} className="flex gap-2 border-b border-ink-800/50 py-1 last:border-0">
              <span className="shrink-0 text-ink-500">{formatTime(l.ts)}</span>
              <span className={`w-14 shrink-0 uppercase ${LEVEL_STYLE[l.level] || 'text-ink-300'}`}>{l.level}</span>
              <span className="w-20 shrink-0 truncate text-ink-400">{l.category}</span>
              <span className="min-w-0 flex-1 break-words text-ink-100">{l.message}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

function statusTone(status: string): any {
  if (status === 'Ready') return 'green';
  if (status === 'Blocked' || status === 'Requires approval') return 'red';
  if (status === 'Substitute proposed' || status === 'Processing') return 'amber';
  if (status === 'Partially collected') return 'cyan';
  return 'default';
}

function MaterialsPanel({ detail, controller, onRefreshAll, onError, onToast, setAppBusy }: any) {
  const plan = detail?.plan;
  const project = detail?.project;
  const [actionBusy, setActionBusy] = useState('');
  const [localError, setLocalError] = useState('');
  const [recipeOpen, setRecipeOpen] = useState<string | null>(null);
  const [editMat, setEditMat] = useState<any | null>(null);
  const [editForm, setEditForm] = useState<any>({});
  const [showInputs, setShowInputs] = useState(false);
  const [showGatherPlan, setShowGatherPlan] = useState(true);
  const [refreshResult, setRefreshResult] = useState('');
  const invObs = detail?.latest_inventory_observation;
  const materials = plan?.materials || [];
  const finish = materials.filter((m: any) => m.role === 'finish');
  const inputs = materials.filter((m: any) => m.role !== 'finish');
  const mode = project?.mode;
  const isSurvival = mode === 'survival';
  const locked = !!detail?.active_job || mode !== 'survival';

  const run = async (label: string, fn: () => Promise<any>, okMsg?: string) => {
    setLocalError('');
    setActionBusy(label);
    try {
      const res = await fn();
      if (okMsg) onToast?.(okMsg);
      await onRefreshAll();
      return res;
    } catch (err: any) {
      setLocalError(err?.message || 'Action failed.');
      await onRefreshAll();
      return null;
    } finally {
      setActionBusy('');
    }
  };

  const patchMaterial = (m: any, body: any) => patch(`/projects/${project.id}/materials/${m.id}`, body).then(async () => { await onRefreshAll(); });

  const openEdit = (m: any) => {
    setEditMat(m);
    setEditForm({
      user_confirmed: m.user_confirmed ?? '',
      visually_confirmed: m.visually_confirmed ?? '',
      estimated_quantity: m.estimated_quantity ?? '',
      blocked_reason: m.blocked_reason || '',
      clear_blocked: false,
    });
  };

  const saveEdit = async () => {
    if (!editMat) return;
    setLocalError('');
    const body: any = {};
    if (editForm.user_confirmed !== '' && editForm.user_confirmed !== null) body.user_confirmed = Math.max(0, Math.floor(Number(editForm.user_confirmed) || 0));
    if (editForm.visually_confirmed !== '' && editForm.visually_confirmed !== null) body.visually_confirmed = Math.max(0, Math.floor(Number(editForm.visually_confirmed) || 0));
    if (editForm.estimated_quantity !== '' && editForm.estimated_quantity !== null) body.estimated_quantity = Math.max(0, Math.floor(Number(editForm.estimated_quantity) || 0));
    if (editForm.clear_blocked) body.clear_blocked = true;
    else if ((editForm.blocked_reason || '') !== (editMat.blocked_reason || '')) body.blocked_reason = editForm.blocked_reason || '';
    if (Object.keys(body).length === 0) {
      setLocalError('Change at least one field first.');
      return;
    }
    setActionBusy('edit-material');
    try {
      await patchMaterial(editMat, body);
      onToast?.(`${editMat.name} updated. Readiness must be confirmed again.`);
      setEditMat(null);
    } catch (err: any) {
      setLocalError(err?.message || 'Could not update material.');
    } finally {
      setActionBusy('');
    }
  };

  const applySubstitute = async (m: any, sub: any) => {
    setActionBusy('substitute');
    setLocalError('');
    try {
      await patchMaterial(m, { substitute_material_id: sub.material_id, substitute_name: sub.name });
      onToast?.(`Substitute approved: ${m.name} → ${sub.name}. Quantities recalculated; approval reset if the plan was approved.`);
      setEditMat(null);
    } catch (err: any) {
      setLocalError(err?.message || 'Substitute failed.');
    } finally {
      setActionBusy('');
    }
  };

  const refreshInventory = async () => {
    setLocalError('');
    setRefreshResult('');
    setActionBusy('inventory');
    try {
      const res = await post(`/projects/${project.id}/materials/refresh-inventory`, {}, { timeoutMs: 0 });
      const obs = res?.observation;
      setRefreshResult(obs ? `${obs.status}. ${obs.notes || ''}` : 'Inventory refreshed.');
      onToast?.(obs ? `Inventory observation: ${obs.status}` : 'Inventory refreshed.');
      await onRefreshAll();
    } catch (err: any) {
      setLocalError(err?.message || 'Inventory refresh failed.');
    } finally {
      setActionBusy('');
    }
  };

  if (!plan) {
    return <div className="p-4"><EmptyState icon={<Package size={26} />} title="No material list yet" text="Generate and approve a plan to calculate the Survival bill of materials." /></div>;
  }

  if (!isSurvival) {
    return (
      <div className="grid gap-3 p-3 sm:p-4 lg:grid-cols-2">
        <div className="rounded-xl border border-ink-700 bg-ink-900/50 p-3.5">
          <div className="label mb-1.5 text-mcb-400">Creative build console</div>
          <div className="space-y-2 text-xs leading-relaxed text-ink-200">
            <p className="font-medium text-white">No material gathering is required in Creative mode.</p>
            <p>The controller opens the Creative inventory with E, clicks the search box, types each palette item, assigns it to its hotbar slot and selects it. Both inventory points must be calibrated on a fresh screenshot before Start.</p>
            <p>Every placement is a single guided click: you aim at the target block in Minecraft and approve the placement. The controller then right-clicks once, releases the mouse, captures a new screenshot and checks for visible change near the crosshair. Or turn on Auto-build in the job panel (experimental): enter your player pose and mouse scale, and the app walks the footprint edge, aims and places with one approval.</p>
            <p>To correct a misplaced block the job placed itself, the controller proposes a removal with separate approval. It never removes existing structures without explicit approval.</p>
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <button className="btn btn-sm" onClick={() => { setActionBusy('capture'); post('/controller/screenshot', { project_id: project.id }, { timeoutMs: 0 }).then(onRefreshAll).catch((e) => setLocalError(e.message)).finally(() => setActionBusy('')); }} disabled={actionBusy === 'capture' || controller?.state === 'running' || controller?.state === 'waiting_approval'}>
              {actionBusy === 'capture' ? <Spinner /> : <Camera size={13} />} Capture screenshot
            </button>
            <span className="text-[10px] self-center text-ink-500">Calibration overlay is in the control rail and Settings.</span>
          </div>
          {localError && <div className="mt-2"><ErrorBanner message={localError} onDismiss={() => setLocalError('')} /></div>}
        </div>
        <div className="rounded-xl border border-ink-700 bg-ink-900/50 p-3.5">
          <div className="label mb-2">Hotbar plan ({plan.palette?.length || 0} slots)</div>
          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            {(plan.palette || []).map((p: any) => (
              <div key={p.minecraft_id || p.material} className="flex items-start gap-2 rounded-lg border border-ink-700 bg-ink-850 px-2.5 py-2">
                <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded bg-mcb-500/20 font-mono text-xs font-bold text-mcb-300">{p.creative_slot}</span>
                <div className="min-w-0">
                  <div className="truncate text-xs font-medium text-white">{p.material}</div>
                  <div className="truncate font-mono text-[10px] text-ink-500">{p.minecraft_id} · {p.role}</div>
                </div>
              </div>
            ))}
          </div>
          <div className="mt-2 text-[10px] leading-relaxed text-ink-500">Slot numbers are the job's assignment. The controller verifies each Creative inventory selection by a visible hotbar change; check it visually too.</div>
        </div>
      </div>
    );
  }

  const status = plan.materials_ready ? 'Ready' : 'Preparing';
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-ink-700/60 px-3 py-2 sm:px-4">
        <Badge tone={plan.materials_ready ? 'green' : 'amber'}>{plan.materials_ready ? 'Ready to build — confirmed' : 'Not ready to build'}</Badge>
        <button className="btn btn-sm" onClick={refreshInventory} disabled={actionBusy === 'inventory' || locked} title="Wait for Minecraft focus, capture a screenshot and try a vision inventory observation. Stays Unknown without a vision provider.">
          {actionBusy === 'inventory' ? <Spinner /> : <Camera size={13} />} {actionBusy === 'inventory' ? 'Waiting for focus…' : 'Refresh Inventory'}
        </button>
        <button className="btn btn-sm" onClick={() => run('recalc', () => post(`/projects/${project.id}/materials/recalculate`), 'Materials recalculated from the current plan. Readiness must be confirmed again.')} disabled={!!actionBusy || locked}>
          {actionBusy === 'recalc' ? <Spinner /> : <RefreshCw size={13} />} Recalculate Materials
        </button>
        <button className="btn btn-sm" onClick={() => run('gather-plan', () => post(`/projects/${project.id}/materials/generate-gathering-plan`), 'Gathering plan generated. It is a checklist; it does not mine anything.')} disabled={!!actionBusy || locked}>
          {actionBusy === 'gather-plan' ? <Spinner /> : <Info size={13} />} Generate Gathering Plan
        </button>
        <button className="btn btn-sm" onClick={() => run('gather-start', () => post(`/projects/${project.id}/materials/gather/start`), 'AI-assisted gathering needs approval. Review the new approval card in the control rail.')} disabled={!!actionBusy || locked || finish.every((m: any) => m.remaining === 0)} title="Request approval for AI-assisted gathering. No auto-navigation, caves or combat.">
          {actionBusy === 'gather-start' ? <Spinner /> : <Play size={13} />} Start Gathering
        </button>
        <button className="btn btn-sm btn-primary" onClick={() => run('ready', () => post(`/projects/${project.id}/materials/ready`), 'Readiness confirmed. Press Start in the control rail and confirm the worksite.')} disabled={!!actionBusy || locked || plan.status !== 'approved'} title={plan.status !== 'approved' ? 'Approve the plan first' : 'Confirm all finish lines are Ready'}>
          {actionBusy === 'ready' ? <Spinner /> : <Check size={13} />} Ready to Build
        </button>
        <span className="ml-auto text-[10px] text-ink-500">{finish.length} finish lines · {inputs.length} raw/input lines</span>
      </div>
      {(localError || refreshResult || invObs) && (
        <div className="space-y-1.5 border-b border-ink-700/60 px-3 py-2 sm:px-4">
          {localError && <ErrorBanner message={localError} onDismiss={() => setLocalError('')} />}
          {refreshResult && <div className="rounded-md border border-signal/25 bg-signal/5 px-2.5 py-2 text-[11px] text-ink-100"><span className="label mr-1 text-signal">Inventory refresh</span>{refreshResult}</div>}
          {invObs && !refreshResult && (
            <div className="text-[10px] leading-relaxed text-ink-400">
              Last inventory observation: <span className="text-ink-200">{invObs.data?.status || 'Unknown'}</span> from {invObs.data?.source || 'unknown'} · {formatTime(invObs.created_at || invObs.ts)} · health {invObs.data?.health ?? 'Unknown'} · hunger {invObs.data?.hunger ?? 'Unknown'} · {invObs.data?.notes || ''}
            </div>
          )}
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-auto">
        <table className="w-full min-w-[980px] border-collapse text-left">
          <thead className="sticky top-0 z-10 bg-ink-850/95 backdrop-blur">
            <tr className="border-b border-ink-700">
              <Th>Material</Th>
              <Th className="text-right">Required</Th>
              <Th className="text-right">Visually confirmed</Th>
              <Th className="text-right">User confirmed</Th>
              <Th className="text-right">Estimated</Th>
              <Th className="text-right">Remaining</Th>
              <Th>Status</Th>
              <Th>Actions</Th>
            </tr>
          </thead>
          <tbody>
            {finish.map((m: any) => (
              <React.Fragment key={m.id}>
                <tr className="border-b border-ink-800/70 align-top hover:bg-ink-800/30">
                  <Td>
                    <div className="font-medium text-white">{m.name}</div>
                    <div className="max-w-[230px] text-[10px] leading-snug text-ink-400">{m.intended_use}</div>
                    <div className="mt-0.5 font-mono text-[9px] text-ink-500">{m.material_id} · P{m.priority}{m.reserve > 0 ? ` · reserve ${m.reserve}` : ''}</div>
                  </Td>
                  <Td className="text-right font-mono">{m.required}</Td>
                  <Td className="text-right font-mono">{m.visually_confirmed === null || m.visually_confirmed === undefined ? <span className="text-ink-500">—</span> : m.visually_confirmed}</Td>
                  <Td className="text-right font-mono">{m.user_confirmed === null || m.user_confirmed === undefined ? <span className="text-ink-500">—</span> : m.user_confirmed}</Td>
                  <Td className="text-right font-mono text-ink-300">{m.estimated_quantity === null || m.estimated_quantity === undefined ? <span className="text-ink-500">—</span> : `~${m.estimated_quantity}`}</Td>
                  <Td className={`text-right font-mono font-semibold ${m.remaining > 0 ? 'text-warn' : 'text-signal'}`}>{m.remaining}</Td>
                  <Td>
                    <Badge tone={statusTone(m.status)}>{m.status}</Badge>
                    {m.requires_approval && <div className="mt-0.5"><Badge tone="red">restricted</Badge></div>}
                    {m.blocked_reason && <div className="mt-0.5 max-w-[150px] text-[10px] leading-snug text-mcb-300">{m.blocked_reason}</div>}
                  </Td>
                  <Td>
                    <div className="flex max-w-[240px] flex-wrap gap-1">
                      <button className="btn btn-sm" onClick={() => patchMaterial(m, { user_confirmed: m.required }).then(() => onToast?.(`${m.name} marked collected (user-confirmed ${m.required}). Readiness needs confirmation.`)).catch((e) => setLocalError(e.message))} disabled={!!actionBusy || locked} title="Set user-confirmed quantity to the required quantity">Mark Collected</button>
                      <button className="btn btn-sm" onClick={() => openEdit(m)} disabled={!!actionBusy || locked}><Info size={12} /> Edit Quantity</button>
                      <button className="btn btn-sm btn-ghost" onClick={() => setRecipeOpen(recipeOpen === m.id ? null : m.id)}>Show Recipe</button>
                      <button className="btn btn-sm btn-ghost" onClick={() => { openEdit(m); setTimeout(() => document.getElementById('substitute-section')?.scrollIntoView({ block: 'nearest' }), 50); }} disabled={!!actionBusy || locked}>Suggest Substitute</button>
                    </div>
                  </Td>
                </tr>
                {recipeOpen === m.id && (
                  <tr className="border-b border-ink-800/70 bg-ink-900/60">
                    <td colSpan={8} className="px-4 py-3">
                      <div className="grid gap-3 text-[11px] leading-relaxed text-ink-200 md:grid-cols-3">
                        <div>
                          <div className="label mb-1">Gathering method & tools</div>
                          <div>{m.gathering_method || '—'}</div>
                          <div className="mt-1 text-ink-400">Tools: {(m.tools || []).join(', ') || 'none listed'}</div>
                          <div className="mt-1 text-ink-400">Source: {m.freshness === 'estimate' ? 'estimate from plan geometry (not an exact measurement)' : m.freshness}</div>
                        </div>
                        <div>
                          <div className="label mb-1">Crafting / processing</div>
                          {m.recipe ? (
                            <div>
                              {Object.entries((m.recipe.ingredients || {}) as Record<string, any>).map(([k, v]) => <div key={k}>{String(v)} × {k}</div>)}
                              <div className="mt-1 text-ink-300">→ {m.recipe.output} × {m.material_id} at {m.recipe.station || 'inventory'}</div>
                              {m.recipe.note && <div className="mt-1 text-ink-400">{m.recipe.note}</div>}
                            </div>
                          ) : (
                            <div className="text-ink-400">No crafting recipe. {m.processing || 'Gather directly.'}</div>
                          )}
                        </div>
                        <div>
                          <div className="label mb-1">Substitutes</div>
                          {(m.substitutes || []).length === 0 ? <div className="text-ink-400">None listed.</div> : m.substitutes.map((s: any) => (
                            <div key={s.material_id} className="mb-1"><span className="text-ink-100">{s.name}</span> <span className="text-ink-400">— {s.note}</span></div>
                          ))}
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </React.Fragment>
            ))}
          </tbody>
        </table>

        {inputs.length > 0 && (
          <div className="border-t border-ink-700/70">
            <button className="flex w-full items-center gap-2 px-3 py-2 text-left text-xs text-ink-200 hover:bg-ink-800/40 sm:px-4" onClick={() => setShowInputs((v) => !v)}>
              {showInputs ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              <span className="font-medium">Raw inputs & utility items ({inputs.length})</span>
              <span className="text-[10px] text-ink-400">Derived from recipe trees for the finish lines above; estimates only. They are not double-counted in finish requirements.</span>
            </button>
            {showInputs && (
              <div className="overflow-x-auto px-3 pb-3 sm:px-4">
                <table className="w-full min-w-[760px] border-collapse">
                  <thead><tr className="border-b border-ink-800"><Th>Input / utility</Th><Th className="text-right">Estimated need</Th><Th className="text-right">Visually</Th><Th className="text-right">User confirmed</Th><Th className="text-right">Remaining</Th><Th>Status</Th><Th>Actions</Th></tr></thead>
                  <tbody>
                    {inputs.map((m: any) => (
                      <tr key={m.id} className="border-b border-ink-800/50 align-top">
                        <Td>
                          <div className="font-medium text-ink-100">{m.name}</div>
                          <div className="text-[10px] text-ink-400">{m.category}{m.derived_for ? ` · for ${m.derived_for}` : ''} · {m.unit}</div>
                          <div className="max-w-[230px] text-[10px] text-ink-400">{m.gathering_method}</div>
                        </Td>
                        <Td className="text-right font-mono">{m.required}</Td>
                        <Td className="text-right font-mono">{m.visually_confirmed ?? '—'}</Td>
                        <Td className="text-right font-mono">{m.user_confirmed ?? '—'}</Td>
                        <Td className="text-right font-mono text-warn">{m.remaining}</Td>
                        <Td><Badge tone={statusTone(m.status)}>{m.status}</Badge></Td>
                        <Td>
                          <div className="flex flex-wrap gap-1">
                            <button className="btn btn-sm" onClick={() => patchMaterial(m, { user_confirmed: m.required }).then(() => onToast?.(`${m.name} marked collected.`)).catch((e) => setLocalError(e.message))} disabled={!!actionBusy || locked}>Mark Collected</button>
                            <button className="btn btn-sm" onClick={() => openEdit(m)} disabled={!!actionBusy || locked}>Edit</button>
                          </div>
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {(plan.gathering_plan?.length > 0) && (
          <div className="border-t border-ink-700/70 px-3 py-2.5 sm:px-4">
            <button className="flex w-full items-center gap-2 text-left" onClick={() => setShowGatherPlan((v) => !v)}>
              {showGatherPlan ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              <span className="label">Gathering checklist ({plan.gathering_plan.length} pending lines)</span>
            </button>
            {showGatherPlan && (
              <div className="mt-2 grid gap-1.5 sm:grid-cols-2">
                {plan.gathering_plan.map((g: any, i: number) => (
                  <div key={g.id || i} className="rounded-lg border border-ink-700 bg-ink-900/50 px-2.5 py-2 text-[11px] leading-relaxed text-ink-200">
                    <div className="font-medium text-ink-100">{g.name || g.title || g.material_id || 'Gathering step'}</div>
                    <div>{(g.remaining !== undefined ? `${g.remaining} remaining · ` : '')}{g.gathering_method || g.instructions || g.description || ''}</div>
                    {g.tools?.length > 0 && <div className="text-ink-400">Tools: {g.tools.join(', ')}</div>}
                    {g.safety_note && <div className="text-warn">{g.safety_note}</div>}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="px-4 py-3 text-[10px] leading-relaxed text-ink-500">
          Confirmed = max(visually confirmed, user confirmed). AI estimates are shown for reference only and never reduce Remaining. Required counts include the plan reserve where listed; estimates are not exact measurements of your world. If the plan changes, this list is recalculated.
        </div>
      </div>

      <Modal
        open={!!editMat}
        onClose={() => setEditMat(null)}
        kicker="Material ledger"
        title={editMat ? `Edit ${editMat.name}` : ''}
        subtitle="Visually confirmed counts come only from screenshot observations you refresh. User confirmed counts are your own entries. Estimated values never reduce Remaining."
        footer={
          <>
            <button className="btn" onClick={() => setEditMat(null)}>Close</button>
            <button className="btn btn-primary" onClick={saveEdit} disabled={actionBusy === 'edit-material'}>{actionBusy === 'edit-material' ? <Spinner /> : <Check size={14} />} Save changes</button>
          </>
        }
      >
        {editMat && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <div>
                <label className="label mb-1 block" htmlFor="mat-user">User-confirmed quantity</label>
                <input id="mat-user" type="number" min={0} className="input" placeholder="Not entered" value={editForm.user_confirmed} onChange={(e) => setEditForm((f: any) => ({ ...f, user_confirmed: e.target.value }))} />
                <div className="mt-1 text-[10px] text-ink-500">Your own count of this item on hand.</div>
              </div>
              <div>
                <label className="label mb-1 block" htmlFor="mat-visual">Visually confirmed quantity</label>
                <input id="mat-visual" type="number" min={0} className="input" placeholder="Unknown" value={editForm.visually_confirmed} onChange={(e) => setEditForm((f: any) => ({ ...f, visually_confirmed: e.target.value }))} />
                <div className="mt-1 text-[10px] text-ink-500">Only from screenshot observation or your correction.</div>
              </div>
              <div>
                <label className="label mb-1 block" htmlFor="mat-est">Estimated quantity</label>
                <input id="mat-est" type="number" min={0} className="input" placeholder="None" value={editForm.estimated_quantity} onChange={(e) => setEditForm((f: any) => ({ ...f, estimated_quantity: e.target.value }))} />
                <div className="mt-1 text-[10px] text-ink-500">Reference only — never subtracted.</div>
              </div>
            </div>
            <div>
              <label className="label mb-1 block" htmlFor="mat-blocked">Blocked reason (optional)</label>
              <input id="mat-blocked" className="input" placeholder="For example: need a diamond pickaxe for obsidian" value={editForm.blocked_reason} onChange={(e) => setEditForm((f: any) => ({ ...f, blocked_reason: e.target.value }))} maxLength={300} />
              <label className="mt-1.5 flex items-center gap-2 text-xs text-ink-300"><input type="checkbox" className="accent-mcb-500" checked={!!editForm.clear_blocked} onChange={(e) => setEditForm((f: any) => ({ ...f, clear_blocked: e.target.checked }))} /> Clear existing blocked reason</label>
            </div>
            <div className="rounded-lg border border-ink-700 bg-ink-900/60 px-3 py-2 text-[11px] text-ink-200">
              Required {editMat.required} · confirmed {editMat.confirmed_quantity} · remaining {editMat.remaining} · status {editMat.status}
              {editMat.requires_approval && <div className="mt-1 text-warn">This is a restricted material. Using it needs approval.</div>}
            </div>
            {editMat.role === 'finish' && (
              <div id="substitute-section">
                <div className="label mb-1.5">Approved substitutes</div>
                {(editMat.substitutes || []).length === 0 ? (
                  <div className="text-xs text-ink-400">No substitutes are listed for this material.</div>
                ) : (
                  <div className="space-y-1.5">
                    {editMat.substitutes.map((s: any) => (
                      <div key={s.material_id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-ink-700 bg-ink-900/50 px-3 py-2">
                        <div className="min-w-0 text-xs">
                          <div className="font-medium text-white">{s.name} <span className="font-mono text-[10px] text-ink-500">{s.material_id}</span></div>
                          <div className="text-[11px] text-ink-300">{s.note}</div>
                        </div>
                        <button className="btn btn-sm" onClick={() => applySubstitute(editMat, s)} disabled={actionBusy === 'substitute' || locked}>{actionBusy === 'substitute' ? <Spinner /> : <Check size={12} />} Use substitute</button>
                      </div>
                    ))}
                  </div>
                )}
                <div className="mt-1.5 text-[10px] leading-relaxed text-ink-500">Approving a substitute changes the design: quantities and raw inputs are recalculated, confirmed counts reset, pending approvals expire and an approved plan becomes draft until you approve it again. Automated gathering never enters the Nether, caves or combat for rare resources without separate approval.</div>
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}

export function BottomDock({
  detail,
  controller,
  logs,
  logsBusy,
  voice,
  settings,
  onUpdateGeneral,
  onSendChat,
  chatBusy,
  chatError,
  setChatError,
  onRefreshAll,
  onRefreshLogs,
  onOpenCalibration,
  onError,
  onToast,
}: any) {
  const [tab, setTab] = useState<'chat' | 'voice' | 'activity' | 'materials'>('chat');
  const [collapsed, setCollapsed] = useState(false);
  const [height, setHeight] = useState<number>(() => Number(localStorage.getItem('mcb_dock_height') || 300));
  const dragRef = useRef<{ startY: number; startH: number } | null>(null);
  const project = detail?.project;
  const isSurvival = project?.mode === 'survival';

  const onDragStart = (e: React.MouseEvent) => {
    if (collapsed) return;
    dragRef.current = { startY: e.clientY, startH: height };
    const onMove = (ev: MouseEvent) => {
      if (!dragRef.current) return;
      const next = Math.min(620, Math.max(170, dragRef.current.startH + (dragRef.current.startY - ev.clientY)));
      setHeight(next);
      localStorage.setItem('mcb_dock_height', String(next));
    };
    const onUp = () => {
      dragRef.current = null;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  };

  const tabs: { id: any; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'chat', label: 'AI Chat', icon: <MessageSquare size={13} /> },
    { id: 'voice', label: 'Voice', icon: <Mic size={13} />, badge: voice.listening || voice.speaking ? 1 : 0 },
    { id: 'activity', label: 'Activity', icon: <Terminal size={13} /> },
    { id: 'materials', label: isSurvival ? 'Materials' : 'Creative Console', icon: <Package size={13} /> },
  ];

  return (
    <section className="shrink-0 border-t border-ink-700/80 bg-ink-850/95 shadow-[0_-18px_40px_-30px_rgba(0,0,0,1)] backdrop-blur-md" aria-label="AI chat, voice, activity and build console">
      {!collapsed && (
        <div className="group flex h-2 cursor-row-resize items-center justify-center border-b border-ink-800/60 hover:bg-mcb-500/10" onMouseDown={onDragStart} title="Drag to resize the dock">
          <span className="h-0.5 w-10 rounded-full bg-ink-600 group-hover:bg-mcb-500" />
        </div>
      )}
      <div className="flex items-center gap-1 overflow-x-auto border-b border-ink-700/70 px-2 sm:px-3">
        {tabs.map((t) => (
          <button key={t.id} className={`tab-btn ${tab === t.id && !collapsed ? 'tab-btn-active' : ''}`} onClick={() => { setTab(t.id); setCollapsed(false); }}>
            {t.icon}
            {t.label}
            {t.badge ? <span className="ml-0.5 h-1.5 w-1.5 animate-blink rounded-full bg-mcb-400" /> : null}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-1 py-1">
          {voice.speaking && (
            <button className="btn btn-sm border-mcb-500/40 text-mcb-200" onClick={voice.stopSpeaking} title="Cancel audio playback only">
              <Square size={11} /> Stop Speaking
            </button>
          )}
          {voice.listening && (
            <button className="btn btn-sm border-mcb-500/40 text-mcb-200" onClick={voice.cancelListening} title="Cancel recording">
              <X size={12} /> Cancel rec
            </button>
          )}
          <button className="btn btn-sm btn-ghost" onClick={() => setCollapsed((v) => !v)} title={collapsed ? 'Expand dock' : 'Collapse dock'}>
            {collapsed ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            <span className="hidden sm:inline">{collapsed ? 'Expand' : 'Collapse'}</span>
          </button>
        </div>
      </div>
      {!collapsed && (
        <div style={{ height }} className="min-h-[170px] overflow-hidden">
          {tab === 'chat' && <ChatPanel detail={detail} voice={voice} onSendChat={onSendChat} chatBusy={chatBusy} chatError={chatError} setChatError={setChatError} />}
          {tab === 'voice' && <div className="h-full overflow-y-auto"><VoicePanel voice={voice} settings={settings} onUpdateGeneral={onUpdateGeneral} project={project} onSendChat={onSendChat} chatBusy={chatBusy} chatError={chatError} setChatError={setChatError} /></div>}
          {tab === 'activity' && <ActivityPanel logs={logs} projectId={project?.id || null} projectName={project?.name} logsBusy={logsBusy} onRefreshLogs={onRefreshLogs} />}
          {tab === 'materials' && <MaterialsPanel detail={detail} controller={controller} onRefreshAll={onRefreshAll} onError={onError} onToast={onToast} />}
        </div>
      )}
    </section>
  );
}
