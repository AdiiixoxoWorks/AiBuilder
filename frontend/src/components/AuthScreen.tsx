import React, { useState } from 'react';
import { ArrowRight, Hammer, KeyRound, Lock, ShieldCheck, WifiOff } from 'lucide-react';
import { post, setCsrfToken } from '../api';
import { ErrorBanner, Spinner } from '../ui';

export function AuthScreen({ onPaired }: { onPaired: () => void }) {
  const [code, setCode] = useState('');
  const [deviceName, setDeviceName] = useState('Local browser');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!code.trim()) {
      setError('Enter the pairing code shown in the controller terminal or pairing_code.txt.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await post('/pair', { code: code.trim(), device_name: deviceName.trim() || 'Local browser' }, { skipAuthEvent: true });
      setCsrfToken(res.csrf_token);
      onPaired();
    } catch (err: any) {
      setError(err?.message || 'Pairing failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid-tex flex min-h-full items-center justify-center px-4 py-10">
      <div className="w-full max-w-md animate-rise">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl border border-mcb-500/50 bg-mcb-500/10 shadow-glow">
            <Hammer size={24} className="text-mcb-400" />
          </div>
          <div>
            <div className="kicker">Local construction workstation</div>
            <h1 className="font-display text-2xl font-bold tracking-tight text-white">Minecraft Builder AI</h1>
          </div>
        </div>

        <div className="panel overflow-hidden">
          <div className="stripe-bar h-1 w-full" />
          <div className="p-6">
            <div className="mb-1 flex items-center gap-2 font-display text-lg font-semibold text-white">
              <KeyRound size={18} className="text-mcb-400" /> Pair this browser
            </div>
            <p className="mb-5 text-sm leading-relaxed text-ink-300">
              This controller runs only on this computer. Enter the one-time pairing code from the controller terminal or from{' '}
              <code className="rounded bg-ink-800 px-1 py-0.5 font-mono text-[11px] text-ink-100">pairing_code.txt</code> in the app data folder.
            </p>
            <form onSubmit={submit} className="space-y-4">
              <div>
                <label htmlFor="pair-code" className="label mb-1.5 block">Pairing code</label>
                <input
                  id="pair-code"
                  className="input text-center font-mono text-lg tracking-[0.28em] uppercase"
                  placeholder="XXXX-XXXX"
                  value={code}
                  onChange={(e) => setCode(e.target.value.toUpperCase())}
                  autoComplete="off"
                  autoFocus
                  spellCheck={false}
                />
              </div>
              <div>
                <label htmlFor="device-name" className="label mb-1.5 block">Device name</label>
                <input id="device-name" className="input" value={deviceName} onChange={(e) => setDeviceName(e.target.value)} maxLength={60} />
              </div>
              {error && <ErrorBanner message={error} onDismiss={() => setError('')} />}
              <button type="submit" className="btn btn-primary w-full py-2.5" disabled={busy}>
                {busy ? <Spinner /> : <ShieldCheck size={16} />}
                {busy ? 'Pairing…' : 'Pair securely'}
                {!busy && <ArrowRight size={15} />}
              </button>
            </form>
          </div>
          <div className="border-t border-ink-700/70 bg-ink-900/50 px-6 py-4">
            <ul className="space-y-2 text-[11px] leading-relaxed text-ink-300">
              <li className="flex gap-2"><Lock size={13} className="mt-0.5 shrink-0 text-signal" /> The session uses an HttpOnly cookie, a CSRF token and Origin checks. The controller listens on 127.0.0.1 only.</li>
              <li className="flex gap-2"><WifiOff size={13} className="mt-0.5 shrink-0 text-signal" /> Never forward this port or expose the controller to the public internet. Remote access is not enabled.</li>
              <li className="flex gap-2"><Hammer size={13} className="mt-0.5 shrink-0 text-signal" /> All game control uses visible mouse and keyboard input. No mods, commands, RCON or world-file access are used.</li>
            </ul>
          </div>
        </div>
        <p className="mt-4 text-center font-mono text-[10px] uppercase tracking-widest text-ink-500">Loopback only · authenticated local controller · v1 API</p>
      </div>
    </div>
  );
}
