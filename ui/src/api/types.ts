export type TabId = "autopilot" | "setup" | "pipeline" | "immich" | "search" | "supervisor";
export type ThemeMode = "system" | "light" | "dark";

export interface ToolStatus {
  present: boolean;
  path?: string;
}

export interface InstallStep {
  tool: string;
  label: string;
  cmd: string[];
  requires_confirm: boolean;
}

export interface PreflightReport {
  platform?: string;
  gpu_name: string;
  vram_gb: number;
  ollama_running: boolean;
  vlm_model_ready: boolean;
  recommended: {
    tier_note: string;
    vlm_model: string;
    whisper_model: string;
  };
  tools: Record<string, ToolStatus>;
  install_plan: InstallStep[];
}

export interface AppConfigState {
  source_mode: string;
  rclone_remote: string;
  archive_dir: string;
  work_dir: string;
  immich_dir: string;
  immich_access_mode: string;
  immich_domain: string;
  cloudflare_tunnel_token: string;
  cloudflare_tunnel_token_set?: boolean;
  immich_url: string;
  immich_api_key: string;
  immich_api_key_set?: boolean;
  write_immich_captions: boolean;
  backup_dir: string;
  vlm_model: string;
  whisper_model: string;
  caption_language: string;
  enable_whisper: boolean;
  write_exif_dates: boolean;
  enable_lossless_jpeg: boolean;
  merge_existing_sidecars: boolean;
  autopilot_include_immich: boolean;
  auto_mirror_backup: boolean;
  portable_mode: boolean;
  ui_theme: ThemeMode;
}

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
}

export interface MediaTechMeta {
  size_bytes?: number;
  width?: number;
  height?: number;
  duration_sec?: number;
  codec?: string;
  camera_make?: string;
  camera_model?: string;
}

export interface MediaDetailItem {
  rel_path: string;
  media_type: string;
  date_iso: string;
  date_source: string;
  size_bytes: number;
  sha256: string;
  dup_group: string;
  people: string[];
  vlm: {
    summary?: string;
    detailed_description?: string;
    tags?: string[];
    ocr_text?: string[];
    setting?: string;
    event_type?: string;
  };
  transcript_text: string;
  transcript_segments: TranscriptSegment[];
  media_meta: MediaTechMeta;
  sidecars?: {
    xmp?: boolean;
    srt?: boolean;
    vtt?: boolean;
  };
}

export interface TelemetryCounts {
  total?: number;
  dated?: number;
  transcribed?: number;
  captioned?: number;
  xmp_written?: number;
}

export interface TelemetryState {
  privacy_boundary?: string;
  stage?: string;
  paused?: boolean;
  counts?: TelemetryCounts;
  error_histogram?: Record<string, number>;
  avg_vlm_ms?: number;
  estimated_remaining_sec?: number;
}

export interface TailscaleStatus {
  installed?: boolean;
  running?: boolean;
  state?: string;
  dns_name?: string;
  auth_url?: string;
}

export interface PromptTemplates {
  version: string;
  system_prompt: string;
  user_prompt: string;
}

export interface VolumeInfo {
  drive: string;
  label: string;
  filesystem: string;
  free_gb: number;
  total_gb: number;
  is_system: boolean;
}

export interface StorageHealthReport {
  filesystem?: string;
  free_gb?: number;
  warnings?: string[];
  volumes?: VolumeInfo[];
}

export interface SearchHit {
  rel_path: string;
  year: number | string;
  month?: number | string;
  day?: number | string;
  media_type: string;
  people?: string;
  summary?: string;
  tags?: string;
  ocr_text?: string;
  transcript_snippet?: string;
}

export interface AppFullState {
  config: Partial<AppConfigState>;
  ai_endpoint_local?: boolean;
  config_warning?: string;
  preflight?: PreflightReport;
  prompts?: PromptTemplates;
  telemetry?: TelemetryState;
  facets?: { years?: string[]; indexed?: number; people?: string[]; tags?: string[]; videos_transcribed?: number };
  tailscale?: TailscaleStatus;
  immich_healthy?: boolean;
  portable_viewer_exists?: boolean;
  bridge_url?: string;
  running?: boolean;
  active_job?: string;
  crash_recovery?: boolean;
  last_job_result?: { ok?: boolean; channel?: string; method?: string; message?: string };
  logs_by_channel?: Record<string, string[]>;
  offline?: boolean;
}
