import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { post } from './api';

export interface VoiceSettings {
  voice_tts_enabled: boolean;
  voice_muted: boolean;
  voice_auto_speak: boolean;
  voice_rate: number;
  voice_pitch: number;
  voice_volume: number;
  voice_name: string;
  speech_lang: string;
  spoken_length: 'short' | 'normal' | 'detailed';
  continuous_listening: boolean;
  conversation_mode: 'conversational' | 'building_companion' | 'quiet';
  personality: string;
}

function speechSupported(): boolean {
  return typeof window !== 'undefined' && 'speechSynthesis' in window && typeof window.SpeechSynthesisUtterance !== 'undefined';
}

function recognitionCtor(): any {
  if (typeof window === 'undefined') return null;
  return (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition || null;
}

export function shortenForSpeech(text: string, length: 'short' | 'normal' | 'detailed'): string {
  let clean = text
    .replace(/```[\s\S]*?```/g, ' Code block omitted.')
    .replace(/[*_#>|`]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  const limits = { short: 190, normal: 430, detailed: 900 };
  const max = limits[length] || 430;
  if (clean.length <= max) return clean;
  const slice = clean.slice(0, max);
  const lastStop = Math.max(slice.lastIndexOf('. '), slice.lastIndexOf('! '), slice.lastIndexOf('? '));
  if (lastStop > max * 0.45) clean = slice.slice(0, lastStop + 1);
  else {
    const lastSpace = slice.lastIndexOf(' ');
    clean = (lastSpace > 0 ? slice.slice(0, lastSpace) : slice) + '…';
  }
  return clean;
}

export class TTSController {
  synth: SpeechSynthesis | null = null;
  current: SpeechSynthesisUtterance | null = null;
  generation = 0;
  onVoicesChanged: (() => void) | null = null;

  constructor() {
    if (speechSupported()) {
      this.synth = window.speechSynthesis;
      this.synth.addEventListener?.('voiceschanged', () => this.onVoicesChanged?.());
    }
  }

  supported() {
    return !!this.synth;
  }

  getVoices(): SpeechSynthesisVoice[] {
    if (!this.synth) return [];
    try {
      return this.synth.getVoices() || [];
    } catch {
      return [];
    }
  }

  stop() {
    this.generation += 1;
    this.current = null;
    if (this.synth) {
      try {
        this.synth.cancel();
      } catch {
        /* ignore */
      }
    }
  }

  speak(
    text: string,
    settings: VoiceSettings,
    handlers: { onStart?: () => void; onEnd?: () => void; onError?: (message: string) => void } = {},
  ) {
    if (!this.synth) {
      handlers.onError?.('Speech synthesis is not supported in this browser.');
      return false;
    }
    const spoken = shortenForSpeech(text, settings.spoken_length || 'normal');
    if (!spoken) {
      handlers.onError?.('Nothing to speak.');
      return false;
    }
    this.stop();
    const generation = this.generation;
    window.setTimeout(() => {
      if (generation !== this.generation || !this.synth) return;
      try {
        if (this.synth.paused) this.synth.resume();
        const u = new SpeechSynthesisUtterance(spoken);
        u.lang = settings.speech_lang || 'en-US';
        u.rate = Math.min(2, Math.max(0.5, Number(settings.voice_rate) || 1));
        u.pitch = Math.min(2, Math.max(0.5, Number(settings.voice_pitch) || 1));
        u.volume = Math.min(1, Math.max(0, settings.voice_volume ?? 1));
        const voices = this.getVoices();
        const chosen =
          voices.find((v) => v.name === settings.voice_name) ||
          voices.find((v) => v.lang === (settings.speech_lang || 'en-US')) ||
          voices.find((v) => v.lang?.startsWith((settings.speech_lang || 'en').split('-')[0])) ||
          voices[0];
        if (chosen) u.voice = chosen;
        u.onstart = () => {
          if (generation === this.generation) handlers.onStart?.();
        };
        u.onend = () => {
          if (generation !== this.generation) return;
          this.current = null;
          handlers.onEnd?.();
        };
        u.onerror = (ev: any) => {
          if (generation !== this.generation) return;
          this.current = null;
          const code = ev?.error || 'unknown';
          if (code === 'interrupted' || code === 'canceled') {
            handlers.onEnd?.();
            return;
          }
          handlers.onError?.(`Speech output error: ${code}`);
          handlers.onEnd?.();
        };
        this.current = u;
        this.synth.speak(u);
      } catch (err: any) {
        handlers.onError?.(`Speech output failed: ${err?.message || 'unknown error'}`);
        handlers.onEnd?.();
      }
    }, 40);
    return true;
  }
}

function voiceState(state: string, detail = '') {
  post('/controller/voice-state', { state, detail }).catch(() => {});
}

export interface UseVoiceOptions {
  settings: VoiceSettings;
  onTranscript: (text: string, confidence: number | null) => void;
}

export function useVoice({ settings, onTranscript }: UseVoiceOptions) {
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const onTranscriptRef = useRef(onTranscript);
  onTranscriptRef.current = onTranscript;
  const ttsRef = useRef<TTSController | null>(null);
  if (!ttsRef.current) ttsRef.current = new TTSController();
  const recognitionRef = useRef<any>(null);
  const wantListeningRef = useRef(false);
  const cancelledRef = useRef(false);
  const finalTextRef = useRef('');
  const confidenceRef = useRef<number | null>(null);
  const submitOnEndRef = useRef(true);
  const restartTimerRef = useRef<number | null>(null);

  const [ttsSupported, setTtsSupported] = useState(speechSupported());
  const [sttSupported, setSttSupported] = useState(!!recognitionCtor());
  const [listening, setListening] = useState(false);
  const [continuousActive, setContinuousActive] = useState(false);
  const [interim, setInterim] = useState('');
  const [transcript, setTranscript] = useState('');
  const [speaking, setSpeaking] = useState(false);
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [permission, setPermission] = useState<'unknown' | 'prompt' | 'granted' | 'denied' | 'unsupported'>(sttSupported ? 'unknown' : 'unsupported');
  const [voiceError, setVoiceError] = useState('');

  useEffect(() => {
    const tts = ttsRef.current!;
    const refresh = () => setVoices(tts.getVoices());
    tts.onVoicesChanged = refresh;
    refresh();
    const t = window.setTimeout(refresh, 350);
    if (navigator.permissions?.query) {
      navigator.permissions
        .query({ name: 'microphone' as PermissionName })
        .then((status) => {
          setPermission(status.state as any);
          status.onchange = () => setPermission(status.state as any);
        })
        .catch(() => {});
    }
    return () => {
      window.clearTimeout(t);
      tts.onVoicesChanged = null;
      tts.stop();
      if (restartTimerRef.current) window.clearTimeout(restartTimerRef.current);
      try {
        recognitionRef.current?.abort?.();
      } catch {
        /* ignore */
      }
      voiceState('idle');
    };
  }, []);

  const speak = useCallback((text: string) => {
    const s = settingsRef.current;
    if (!ttsRef.current?.supported()) {
      setVoiceError('Speech synthesis is not supported in this browser.');
      return;
    }
    if (s.voice_muted || !s.voice_tts_enabled) return;
    setVoiceError('');
    ttsRef.current.speak(text, s, {
      onStart: () => {
        setSpeaking(true);
        voiceState('speaking');
      },
      onEnd: () => {
        setSpeaking(false);
        if (!listening) voiceState('idle');
      },
      onError: (message) => {
        setSpeaking(false);
        setVoiceError(message);
      },
    });
  }, [listening]);

  const stopSpeaking = useCallback(() => {
    ttsRef.current?.stop();
    setSpeaking(false);
    voiceState(listening ? 'listening' : 'idle');
  }, [listening]);

  const buildRecognition = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor) return null;
    const rec = new Ctor();
    rec.lang = settingsRef.current.speech_lang || 'en-US';
    rec.continuous = !!settingsRef.current.continuous_listening;
    rec.interimResults = true;
    rec.maxAlternatives = 1;
    rec.onstart = () => {
      setListening(true);
      setVoiceError('');
      setPermission('granted');
      voiceState('listening');
    };
    rec.onresult = (event: any) => {
      let interimText = '';
      let conf: number | null = null;
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const alt = result[0];
        if (result.isFinal) {
          finalTextRef.current = `${finalTextRef.current} ${alt.transcript}`.trim();
          if (typeof alt.confidence === 'number' && alt.confidence > 0) conf = alt.confidence;
        } else {
          interimText += alt.transcript;
        }
      }
      if (conf !== null) confidenceRef.current = conf;
      setInterim(interimText);
      setTranscript(`${finalTextRef.current} ${interimText}`.trim());
      if (finalTextRef.current) voiceState('recognizing', finalTextRef.current.slice(0, 80));
    };
    rec.onerror = (event: any) => {
      const code = event?.error || 'unknown';
      const messages: Record<string, string> = {
        'not-allowed': 'Microphone permission was denied. Allow microphone access in the browser, then try again.',
        'service-not-allowed': 'Speech recognition is not allowed in this browser or context.',
        'no-speech': 'No speech was detected. Hold the microphone button and speak clearly.',
        'audio-capture': 'No microphone was found. Check your input device and try again.',
        network: 'Voice input needs internet in this browser (the browser uses an online speech service). Use the “Type a prompt instead” box, or open this page in Chrome or Edge with internet.',
        'language-not-supported': 'The selected speech language is not supported by this browser.',
        aborted: '',
      };
      if (code === 'not-allowed' || code === 'service-not-allowed') setPermission('denied');
      const message = messages[code] ?? `Speech recognition error: ${code}`;
      setVoiceError(message);
      if (message) voiceState('error', message);
    };
    rec.onend = () => {
      setListening(false);
      const text = finalTextRef.current.trim();
      const shouldSubmit = submitOnEndRef.current && !cancelledRef.current;
      if (shouldSubmit && text) {
        const conf = confidenceRef.current;
        finalTextRef.current = '';
        confidenceRef.current = null;
        setTranscript('');
        setInterim('');
        onTranscriptRef.current(text, conf);
      } else if (cancelledRef.current) {
        finalTextRef.current = '';
        confidenceRef.current = null;
        setTranscript('');
        setInterim('');
        voiceState('idle');
      }
      if (wantListeningRef.current && settingsRef.current.continuous_listening && !cancelledRef.current) {
        restartTimerRef.current = window.setTimeout(() => {
          if (wantListeningRef.current) startRecognitionInternal(true);
        }, 450);
      } else {
        if (!speaking) voiceState('idle');
        if (!settingsRef.current.continuous_listening) setContinuousActive(false);
      }
    };
    return rec;
  }, [speaking]);

  const startRecognitionInternal = useCallback(
    (keepContinuous = false) => {
      if (!recognitionCtor()) {
        setSttSupported(false);
        setVoiceError('Speech recognition is not supported in this browser. Use current Chrome or Edge, or type your message.');
        voiceState('unsupported', 'Speech recognition unsupported');
        return;
      }
      stopSpeaking();
      cancelledRef.current = false;
      submitOnEndRef.current = true;
      try {
        if (recognitionRef.current) {
          try {
            recognitionRef.current.onend = null;
            recognitionRef.current.abort();
          } catch {
            /* ignore */
          }
        }
        const rec = buildRecognition();
        if (!rec) return;
        recognitionRef.current = rec;
        wantListeningRef.current = true;
        if (keepContinuous) setContinuousActive(true);
        rec.start();
      } catch (err: any) {
        setVoiceError(`Could not start microphone: ${err?.message || 'unknown error'}`);
        setListening(false);
      }
    },
    [buildRecognition, stopSpeaking],
  );

  const startListening = useCallback(() => {
    setTranscript('');
    setInterim('');
    finalTextRef.current = '';
    confidenceRef.current = null;
    voiceState('listening');
    startRecognitionInternal(!!settingsRef.current.continuous_listening);
  }, [startRecognitionInternal]);

  const stopListening = useCallback(() => {
    wantListeningRef.current = false;
    setContinuousActive(false);
    submitOnEndRef.current = true;
    try {
      recognitionRef.current?.stop?.();
    } catch {
      /* ignore */
    }
  }, []);

  const cancelListening = useCallback(() => {
    wantListeningRef.current = false;
    setContinuousActive(false);
    cancelledRef.current = true;
    submitOnEndRef.current = false;
    if (restartTimerRef.current) window.clearTimeout(restartTimerRef.current);
    finalTextRef.current = '';
    confidenceRef.current = null;
    setTranscript('');
    setInterim('');
    try {
      recognitionRef.current?.abort?.();
    } catch {
      /* ignore */
    }
    setListening(false);
    voiceState('idle');
  }, []);

  const toggleContinuous = useCallback(() => {
    if (continuousActive || listening) {
      wantListeningRef.current = false;
      setContinuousActive(false);
      stopListening();
    } else {
      startRecognitionInternal(true);
    }
  }, [continuousActive, listening, startRecognitionInternal, stopListening]);

  return useMemo(
    () => ({
      ttsSupported,
      sttSupported,
      listening,
      continuousActive,
      interim,
      transcript,
      speaking,
      voices,
      permission,
      voiceError,
      setVoiceError,
      speak,
      stopSpeaking,
      startListening,
      stopListening,
      cancelListening,
      toggleContinuous,
    }),
    [ttsSupported, sttSupported, listening, continuousActive, interim, transcript, speaking, voices, permission, voiceError, speak, stopSpeaking, startListening, stopListening, cancelListening, toggleContinuous],
  );
}

export type VoiceApi = ReturnType<typeof useVoice>;
