export type Mode = 'creative' | 'survival';

export interface ProjectSummary {
  id: string;
  name: string;
  description: string;
  mode: Mode;
  style: string;
  footprint_w: number;
  footprint_d: number;
  height: number;
  created_at: string;
  updated_at: string;
  plan_id: string | null;
  plan_status: string | null;
  plan_title: string | null;
  plan_version: number | null;
  steps_total: number;
  steps_completed: number;
  materials_ready: boolean;
  latest_job: any | null;
  blueprint_version?: number | null;
  construction_mode?: string | null;
}

export interface ProjectDetail {
  project: any;
  images: any[];
  plan: any | null;
  suggestions: any[];
  chat: any[];
  approvals: any[];
  pending_approvals: any[];
  jobs: any[];
  latest_job: any | null;
  active_job: any | null;
  checkpoints: any[];
  latest_checkpoint: any | null;
  screenshots: any[];
  latest_inventory_observation: any | null;
  recovery: any | null;
  can_start: { allowed: boolean; reasons: string[] };
  blueprint?: any | null;
  blueprints?: any[];
  terrain?: any | null;
}

export interface ControllerStatus {
  state: 'idle' | 'running' | 'waiting_approval' | 'paused' | 'stopped' | 'completed';
  owner: 'user' | 'ai';
  job_id: string | null;
  project_id: string | null;
  job_kind?: string | null;
  job_status?: string | null;
  pause_reason: string;
  stop_reason: string;
  pending_approval: any | null;
  step_index: number;
  step_count: number;
  repeat_index?: number;
  repeat_total?: number;
  step_title?: string | null;
  phase_id?: string | null;
  phase_title?: string | null;
  current_task: string;
  verified_actions: number;
  total_actions_planned: number;
  last_verified_action: string;
  last_verification: any | null;
  worker_alive: boolean;
  selftest_passed: boolean;
  manual_active: boolean;
  manual_focus_waiting?: boolean;
  ws_clients: number;
  hotkey: { available: boolean; label: string; error?: string };
  backend: any;
  calibration: Record<string, { x: number; y: number } | null>;
  permissions: any;
  foreground_app: any;
  game_focused: boolean;
  held_inputs: { keys: string[]; buttons: string[] };
  last_screenshot_id?: string | null;
  last_screenshot_at?: string | null;
  [key: string]: any;
}

export interface ProviderInfo {
  active_provider: 'mock' | 'freebuff' | 'nvidia' | 'ollama' | 'openai_compatible';
  active_label: string;
  active_model: string;
  supports_vision: boolean;
  is_external: boolean;
  allow_external_images: boolean;
  temperature: number;
  timeout_seconds: number;
  freebuff_model?: string | null;
  nvidia_model?: string | null;
  nvidia_supports_vision?: boolean | null;
  ollama_model?: string | null;
  ollama_base_url?: string | null;
  ollama_supports_vision?: boolean | null;
  openai_model?: string | null;
  openai_base_url?: string | null;
  openai_supports_vision?: boolean | null;
  freebuff_base_url: string;
  freebuff_models: string[];
  nvidia_base_url: string;
  nvidia_models: string[];
  keys: any;
  catalog: any[];
  status?: any | null;
}

export interface LogEntry {
  id?: number;
  ts: string;
  level: string;
  category: string;
  message: string;
  project_id?: string | null;
  job_id?: string | null;
  data?: any;
}

export interface Bootstrap {
  app: any;
  projects: ProjectSummary[];
  active_project: ProjectDetail | null;
  jobs: any[];
  controller: ControllerStatus;
  provider: ProviderInfo;
  general: any;
  voice_state: any;
  screenshots_latest: any | null;
}
