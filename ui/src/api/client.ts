import type { AppFullState, MediaDetailItem, SearchHit, ThemeMode } from "./types";

const THEME_STORE_KEY = "vaultpilot.ui_theme.v1";
const REMOTE_HOST_KEY = "vaultpilot.remote_host.v1";
const REMOTE_TOKEN_KEY = "vaultpilot.remote_token.v1";

const SAMPLE_DETAILS: Record<string, MediaDetailItem> = {
  "2024/family_lake_sunset.jpg": {
    rel_path: "2024/family_lake_sunset.jpg",
    media_type: "image",
    date_iso: "2024-07-14",
    date_source: "exif",
    size_bytes: 2450120,
    sha256: "demo-sha256-lake",
    dup_group: "",
    people: ["Alex", "Dana"],
    vlm: {
      summary: "Warm lake dock view at dusk with cedar canoe.",
      detailed_description: "Wooden dock stretching into calm water with warm golden sky reflections.",
      tags: ["lake", "sunset", "canoe", "family"],
      ocr_text: [],
      setting: "outdoor",
      event_type: "vacation",
    },
    transcript_text: "",
    transcript_segments: [],
    media_meta: { width: 4032, height: 3024, camera_make: "Sample", camera_model: "Archive Lens" },
    sidecars: { xmp: true, srt: false, vtt: false },
  },
  "2023/workshop_bench_tour.mp4": {
    rel_path: "2023/workshop_bench_tour.mp4",
    media_type: "video",
    date_iso: "2023-11-02",
    date_source: "path",
    size_bytes: 18420100,
    sha256: "demo-sha256-workshop",
    dup_group: "",
    people: ["Sam"],
    vlm: {
      summary: "Shop walkthrough explaining dust collection routing.",
      detailed_description: "Home woodworking shop bench with blast gate ductwork and airflow gauge.",
      tags: ["workshop", "video", "transcript"],
      ocr_text: ["AIRFLOW 400 CFM"],
      setting: "indoor",
      event_type: "everyday",
    },
    transcript_text: "Connecting the blast gate to the main trunk keeps noise down. Check the filter clamp before starting.",
    transcript_segments: [
      { start: 0.0, end: 4.2, text: "Connecting the blast gate to the main trunk keeps noise down." },
      { start: 4.3, end: 8.5, text: "Check the filter clamp before starting." },
    ],
    media_meta: { width: 1920, height: 1080, duration_sec: 12.4, codec: "h264" },
    sidecars: { xmp: true, srt: true, vtt: true },
  },
};

const SAMPLE_ARCHIVE: SearchHit[] = [
  {
    rel_path: "2024/family_lake_sunset.jpg",
    year: 2024,
    month: 7,
    day: 14,
    media_type: "image",
    people: "Alex, Dana",
    summary: "Warm lake dock view at dusk with cedar canoe.",
    ocr_text: "",
    transcript_snippet: "",
    tags: "lake,sunset,canoe,family"
  },
  {
    rel_path: "2023/workshop_bench_tour.mp4",
    year: 2023,
    month: 11,
    day: 2,
    media_type: "video",
    people: "Sam",
    summary: "Shop walkthrough explaining dust collection routing.",
    ocr_text: "AIRFLOW 400 CFM",
    transcript_snippet: "Connecting the blast gate to the main trunk keeps noise down.",
    tags: "workshop,video,transcript"
  }
];

function readLocalTheme(): ThemeMode {
  try {
    const raw = window.localStorage.getItem(THEME_STORE_KEY);
    if (raw === "light" || raw === "dark" || raw === "system") return raw;
  } catch {
    return "system";
  }
  return "system";
}

function saveLocalTheme(mode: string): void {
  try {
    window.localStorage.setItem(THEME_STORE_KEY, mode || "system");
  } catch {
    // Ignore restricted storage environments.
  }
}

export function loadRemoteCompanionSettings(): { url: string; token: string } {
  try {
    return {
      url: window.localStorage.getItem(REMOTE_HOST_KEY) || "",
      token: window.localStorage.getItem(REMOTE_TOKEN_KEY) || ""
    };
  } catch {
    return { url: "", token: "" };
  }
}

export function saveRemoteCompanionSettings(url: string, token: string): void {
  try {
    window.localStorage.setItem(REMOTE_HOST_KEY, url.trim());
    window.localStorage.setItem(REMOTE_TOKEN_KEY, token.trim());
  } catch {
    // Ignore restricted storage environments.
  }
}

function getInjectedMetaToken(): string {
  const tokenEl = document.querySelector('meta[name="vaultpilot-token"]');
  return tokenEl ? String(tokenEl.getAttribute("content") || "") : "";
}

export function isStaticPreviewHost(): boolean {
  if (typeof window === "undefined") return false;
  const proto = window.location.protocol;
  const host = window.location.hostname;
  return !proto.startsWith("http") || host === "dontkwo.github.io" || host === "appassets.androidplatform.net";
}

export function buildThumbUrl(relPath: string): string {
  const remote = loadRemoteCompanionSettings();
  const baseUrl = remote.url ? remote.url.replace(/\/+$/, "") : "";
  const token = remote.token || getInjectedMetaToken();
  const tokenParam = token ? `&token=${encodeURIComponent(token)}` : "";
  return `${baseUrl}/thumb?rel=${encodeURIComponent(relPath)}${tokenParam}`;
}

export function buildMediaUrl(relPath: string): string {
  const remote = loadRemoteCompanionSettings();
  const baseUrl = remote.url ? remote.url.replace(/\/+$/, "") : "";
  const token = remote.token || getInjectedMetaToken();
  const tokenParam = token ? `&token=${encodeURIComponent(token)}` : "";
  return `${baseUrl}/media?rel=${encodeURIComponent(relPath)}${tokenParam}`;
}

export function buildSubtitleUrl(relPath: string): string {
  const remote = loadRemoteCompanionSettings();
  const baseUrl = remote.url ? remote.url.replace(/\/+$/, "") : "";
  const token = remote.token || getInjectedMetaToken();
  const tokenParam = token ? `&token=${encodeURIComponent(token)}` : "";
  return `${baseUrl}/subtitles?rel=${encodeURIComponent(relPath)}${tokenParam}`;
}

async function handleOfflineDemoCall(method: string, params: unknown[]): Promise<Record<string, unknown>> {
  if (method === "get_state") {
    const state: AppFullState = {
      offline: true,
      config: {
        source_mode: "local",
        archive_dir: "sample-archive",
        work_dir: ".vaultpilot/work",
        vlm_model: "qwen3-vl:4b",
        whisper_model: "large-v3-turbo",
        caption_language: "en",
        ui_theme: readLocalTheme()
      },
      preflight: {
        gpu_name: "Browser Client Session",
        vram_gb: 0,
        ollama_running: false,
        vlm_model_ready: false,
        recommended: {
          tier_note: "Static preview mode active. Connect a Tailscale host under Agent Bridge or launch VaultPilot Desktop for local GPU indexing.",
          vlm_model: "qwen3-vl:4b",
          whisper_model: "large-v3-turbo"
        },
        tools: {
          ffmpeg: { present: false },
          exiftool: { present: false },
          ollama: { present: false },
          docker: { present: false }
        },
        install_plan: []
      },
      telemetry: {
        privacy_boundary: "sanitized_telemetry_only",
        stage: "idle",
        paused: false,
        counts: { total: 2, dated: 2, transcribed: 1, captioned: 2, xmp_written: 2 }
      },
      facets: {
        indexed: SAMPLE_ARCHIVE.length,
        years: ["2024", "2023"],
        people: ["Alex", "Dana", "Sam"],
        tags: ["lake", "sunset", "canoe", "family", "workshop", "video", "transcript"],
        videos_transcribed: 1
      }
    };
    return state as unknown as Record<string, unknown>;
  }
  if (method === "save_settings") {
    const cfg = (params[0] || {}) as Record<string, unknown>;
    if (typeof cfg.ui_theme === "string") saveLocalTheme(cfg.ui_theme);
    return { ok: true, offline: true, message: "Preferences saved in client session." };
  }
  if (method === "search_archive") {
    const query = String(params[0] || "").trim().toLowerCase();
    const yearFilter = params[2] ? Number(params[2]) : null;
    const typeFilter = String(params[3] || "");
    const personFilter = String(params[4] || "").trim().toLowerCase();
    const tagFilter = String(params[5] || "").trim().toLowerCase();
    const matched = filterSampleArchive(SAMPLE_ARCHIVE, query, yearFilter, typeFilter, personFilter, tagFilter);
    return {
      ok: true,
      count: matched.length,
      results: matched,
      facets: {
        indexed: SAMPLE_ARCHIVE.length,
        years: ["2024", "2023"],
        people: ["Alex", "Dana", "Sam"],
        tags: ["lake", "sunset", "canoe", "family", "workshop", "video", "transcript"],
        videos_transcribed: 1
      }
    };
  }
  if (method === "get_media_detail") {
    const rel = String(params[0] || "");
    const item = SAMPLE_DETAILS[rel];
    return item ? { ok: true, item } : { ok: false, message: "Item not found in demo catalog." };
  }
  if (method === "update_item_metadata") {
    const rel = String(params[0] || "");
    const item = SAMPLE_DETAILS[rel];
    return item ? { ok: true, item, offline: true } : { ok: false, message: "Item not found." };
  }
  if (method === "browse_folder") {
    return {
      ok: false,
      headless: true,
      message: "Folder browsing runs on the VaultPilot desktop app (Windows, macOS, and Linux)."
    };
  }
  if (method === "save_prompt_templates") {
    return { ok: true, offline: true, message: "Prompt template validated in client preview." };
  }
  return {
    ok: true,
    offline: true,
    message: "Local worker operations run on your VaultPilot desktop PC or configured Tailscale companion host."
  };
}

export function filterSampleArchive(
  items: SearchHit[],
  query: string,
  yearFilter: number | null,
  typeFilter: string,
  personFilter: string = "",
  tagFilter: string = ""
): SearchHit[] {
  return items.filter((row: SearchHit): boolean => {
    if (yearFilter && Number(row.year) !== yearFilter) return false;
    if (typeFilter && row.media_type !== typeFilter) return false;
    if (personFilter && !String(row.people || "").toLowerCase().includes(personFilter)) return false;
    if (tagFilter && !String(row.tags || "").toLowerCase().includes(tagFilter)) return false;
    if (!query) return true;
    const haystack = [row.rel_path, row.summary, row.tags, row.people, row.transcript_snippet].join(" ").toLowerCase();
    return query.split(/\s+/).every((tok: string): boolean => haystack.includes(tok));
  });
}

export async function callVaultPilotApi<T = Record<string, unknown>>(
  method: string,
  params: unknown[] = []
): Promise<T> {
  if (method === "browse_folder") {
    const tauri = (window as unknown as { __TAURI_INTERNALS__?: { invoke?: (cmd: string, args?: Record<string, unknown>) => Promise<unknown> } }).__TAURI_INTERNALS__;
    if (tauri && typeof tauri.invoke === "function") {
      try {
        const picked = await tauri.invoke("pick_directory", { initialDir: String(params[0] || "") });
        if (picked && typeof picked === "object") {
          return picked as T;
        }
      } catch {
        // Fall through cleanly to backend bridge when plugin dialog isn't used.
      }
    }
  }

  const pywebview = (window as unknown as { pywebview?: { api?: Record<string, (...args: unknown[]) => Promise<T>> } }).pywebview;
  if (pywebview?.api && typeof pywebview.api[method] === "function") {
    return await pywebview.api[method](...params);
  }

  const remote = loadRemoteCompanionSettings();
  const baseUrl = remote.url ? remote.url.replace(/\/+$/, "") : "";
  if (isStaticPreviewHost() && !baseUrl) {
    return (await handleOfflineDemoCall(method, params)) as T;
  }

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const token = remote.token || getInjectedMetaToken();
  if (token) {
    headers["X-VaultPilot-Token"] = token;
  }

  try {
    const resp = await fetch(`${baseUrl}/api/${method}`, {
      method: "POST",
      headers,
      body: JSON.stringify({ params })
    });
    if (!resp.ok) {
      if ((resp.status === 404 || resp.status === 405 || resp.status === 501) && !baseUrl) {
        return (await handleOfflineDemoCall(method, params)) as T;
      }
      const errText = await resp.text();
      throw new Error(errText || `HTTP ${resp.status}`);
    }
    return (await resp.json()) as T;
  } catch (err) {
    if (isStaticPreviewHost() && !baseUrl) {
      return (await handleOfflineDemoCall(method, params)) as T;
    }
    throw err;
  }
}

export async function runOfflineSmokeCheck(method: string, params: unknown[] = []): Promise<Record<string, unknown>> {
  return await handleOfflineDemoCall(method, params);
}
