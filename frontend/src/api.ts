const API = '/api/v1';
let csrfToken = sessionStorage.getItem('mcb_csrf') || '';

export class ApiError extends Error {
  status: number;
  code: string;
  data: any;

  constructor(message: string, status: number, code = '', data: any = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

export function setCsrfToken(token: string | null) {
  csrfToken = token || '';
  if (token) sessionStorage.setItem('mcb_csrf', token);
  else sessionStorage.removeItem('mcb_csrf');
}

export function getCsrfToken() {
  return csrfToken;
}

function formatValidationDetail(detail: any): string {
  if (!detail) return '';
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const loc = Array.isArray(d.loc) ? d.loc.filter((x: any) => x !== 'body').join('.') : '';
        return `${loc ? loc + ': ' : ''}${d.msg || JSON.stringify(d)}`;
      })
      .join('; ');
  }
  return JSON.stringify(detail);
}

interface RequestOptions {
  method?: string;
  body?: any;
  formData?: FormData;
  signal?: AbortSignal;
  timeoutMs?: number;
  skipAuthEvent?: boolean;
}

export async function api<T = any>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = (options.method || 'GET').toUpperCase();
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }
  if (method !== 'GET' && method !== 'HEAD' && csrfToken) {
    headers['X-MCB-CSRF'] = csrfToken;
  }
  const controller = new AbortController();
  const timeout = options.timeoutMs ? window.setTimeout(() => controller.abort(), options.timeoutMs) : null;
  // Long operations (plan generation with a model, focus waits) pass timeoutMs = 0 to disable the client timeout.
  const signal = options.signal || controller.signal;
  try {
    const res = await fetch(`${API}${path}`, { method, headers, body, credentials: 'same-origin', signal });
    const contentType = res.headers.get('content-type') || '';
    let payload: any = null;
    if (contentType.includes('application/json')) {
      payload = await res.json().catch(() => null);
    } else {
      payload = await res.text().catch(() => '');
    }
    if (!res.ok) {
      const detail = formatValidationDetail(payload?.detail ?? payload ?? res.statusText);
      const err = new ApiError(detail || `Request failed (${res.status})`, res.status, payload?.code || '', payload?.data ?? null);
      if (res.status === 401 && !options.skipAuthEvent) {
        window.dispatchEvent(new CustomEvent('mcb:unauthorized'));
      }
      throw err;
    }
    return payload as T;
  } catch (err: any) {
    if (err?.name === 'AbortError') {
      throw new ApiError('The request timed out. Check the controller and try again.', 408, 'timeout');
    }
    throw err;
  } finally {
    if (timeout) window.clearTimeout(timeout);
  }
}

export const get = <T = any>(path: string, opts: RequestOptions = {}) => api<T>(path, { ...opts, method: 'GET' });
export const post = <T = any>(path: string, body?: any, opts: RequestOptions = {}) => api<T>(path, { ...opts, method: 'POST', body });
export const patch = <T = any>(path: string, body?: any, opts: RequestOptions = {}) => api<T>(path, { ...opts, method: 'PATCH', body });
export const put = <T = any>(path: string, body?: any, opts: RequestOptions = {}) => api<T>(path, { ...opts, method: 'PUT', body });
export const del = <T = any>(path: string, opts: RequestOptions = {}) => api<T>(path, { ...opts, method: 'DELETE' });

export async function uploadImages(projectId: string, files: File[]): Promise<any> {
  const fd = new FormData();
  files.forEach((f) => fd.append('files', f, f.name));
  return api(`/projects/${projectId}/references`, { method: 'POST', formData: fd });
}

export function screenshotUrl(screenshotId: string | null | undefined, cacheBust?: string | number): string {
  if (!screenshotId) return '';
  return `${API}/screenshots/${screenshotId}/image${cacheBust ? `?t=${cacheBust}` : ''}`;
}

export function referenceUrl(imageId: string): string {
  return `${API}/references/${imageId}/image`;
}

export async function downloadLogs(projectId: string | null, format: 'ndjson' | 'txt') {
  const qs = new URLSearchParams();
  if (projectId) qs.set('project_id', projectId);
  qs.set('format', format);
  const res = await fetch(`${API}/logs/export?${qs.toString()}`, { credentials: 'same-origin' });
  if (!res.ok) throw new ApiError('Could not export logs', res.status);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `minecraft-builder-activity.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export function formatTime(ts?: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

export function formatDateTime(ts?: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function relativeTime(ts?: string | null): string {
  if (!ts) return 'never';
  const t = new Date(ts).getTime();
  if (Number.isNaN(t)) return 'unknown';
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 5) return 'just now';
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
