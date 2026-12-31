import React, { useCallback, useEffect, useRef, useState } from "react";
import { callVaultPilotApi, runOfflineSmokeCheck } from "./api/client";
import type {
  AppConfigState,
  AppFullState,
  MediaDetailItem,
  PreflightReport,
  PromptTemplates,
  SearchHit,
  StorageHealthReport,
  TabId,
  TailscaleStatus,
  TelemetryState,
  ThemeMode,
} from "./api/types";
import { AutopilotTab } from "./components/AutopilotTab";
import { ImmichDrivesTab } from "./components/ImmichDrivesTab";
import { PipelineTab } from "./components/PipelineTab";
import { SearchTab } from "./components/SearchTab";
import { SetupTab } from "./components/SetupTab";
import { SupervisorTab } from "./components/SupervisorTab";
import { IconCrossfade } from "./ui/MotionPrimitives";

const TAB_ITEMS: { id: TabId; label: string }[] = [
  { id: "autopilot", label: "Autopilot" },
  { id: "setup", label: "Setup" },
  { id: "pipeline", label: "Pipeline" },
  { id: "immich", label: "Drives & Immich" },
  { id: "search", label: "Library & Viewer" },
  { id: "supervisor", label: "Agent Bridge" },
];

const THEME_ORDER: ThemeMode[] = ["system", "light", "dark"];

const DEFAULT_CONFIG: AppConfigState = {
  source_mode: "local",
  rclone_remote: "",
  archive_dir: "",
  work_dir: "",
  immich_dir: "",
  immich_access_mode: "tailscale",
  immich_domain: "",
  cloudflare_tunnel_token: "",
  immich_url: "",
  immich_api_key: "",
  write_immich_captions: false,
  backup_dir: "",
  vlm_model: "qwen3-vl:4b",
  whisper_model: "large-v3-turbo",
  caption_language: "en",
  enable_whisper: true,
  write_exif_dates: false,
  enable_lossless_jpeg: false,
  merge_existing_sidecars: false,
  autopilot_include_immich: false,
  auto_mirror_backup: false,
  portable_mode: true,
  ui_theme: "system",
};

const DEFAULT_PROMPTS: PromptTemplates = {
  version: "1",
  system_prompt: "",
  user_prompt: "",
};

function applyThemeToDom(mode: ThemeMode): void {
  const systemLight = window.matchMedia("(prefers-color-scheme: light)").matches;
  const resolved = mode === "system" ? (systemLight ? "light" : "dark") : mode;
  document.documentElement.dataset.theme = resolved;
}

declare global {
  interface Window {
    VAULTPILOT?: { ready: boolean; selfTest: () => Record<string, unknown> };
    VAULTPILOT_OFFLINE?: { call: (method: string, params?: unknown[]) => Promise<Record<string, unknown>> };
  }
}

/** Root Astryx shell orchestrating VaultPilot tabs, config sync, telemetry polling, and search. */
export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<TabId>("autopilot");
  const [themeMode, setThemeMode] = useState<ThemeMode>("system");
  const [config, setConfig] = useState<AppConfigState>(DEFAULT_CONFIG);
  const [prompts, setPrompts] = useState<PromptTemplates>(DEFAULT_PROMPTS);
  const [preflight, setPreflight] = useState<PreflightReport | undefined>(undefined);
  const [telemetry, setTelemetry] = useState<TelemetryState | undefined>(undefined);
  const [tailscale, setTailscale] = useState<TailscaleStatus | undefined>(undefined);
  const [immichHealthy, setImmichHealthy] = useState<boolean>(false);
  const [aiEndpointLocal, setAiEndpointLocal] = useState<boolean>(true);
  const [bridgeUrl, setBridgeUrl] = useState<string>("");
  const [running, setRunning] = useState<boolean>(false);
  const [crashRecovery, setCrashRecovery] = useState<boolean>(false);
  const [offline, setOffline] = useState<boolean>(false);
  const [logsByChannel, setLogsByChannel] = useState<Record<string, string[]>>({});
  const [allowSystem, setAllowSystem] = useState<boolean>(false);
  const [lockingConfig, setLockingConfig] = useState<boolean>(false);
  const [banner, setBanner] = useState<{ text: string; error: boolean } | null>(null);
  const [immichStatusOverride, setImmichStatusOverride] = useState<string>("");
  const [storageHealth, setStorageHealth] = useState<StorageHealthReport | undefined>(undefined);
  const [years, setYears] = useState<string[]>([]);
  const [peopleList, setPeopleList] = useState<string[]>([]);
  const [topTags, setTopTags] = useState<string[]>([]);
  const [indexedCount, setIndexedCount] = useState<number>(0);
  const [videosTranscribed, setVideosTranscribed] = useState<number>(0);

  const [searchQuery, setSearchQuery] = useState<string>("");
  const [yearFilter, setYearFilter] = useState<string>("");
  const [typeFilter, setTypeFilter] = useState<string>("");
  const [personFilter, setPersonFilter] = useState<string>("");
  const [tagFilter, setTagFilter] = useState<string>("");
  const [searching, setSearching] = useState<boolean>(false);
  const [searchResults, setSearchResults] = useState<SearchHit[]>([]);
  const [searchCount, setSearchCount] = useState<number | null>(null);
  const [searchError, setSearchError] = useState<boolean>(false);
  const [activeDetail, setActiveDetail] = useState<MediaDetailItem | null>(null);

  const tabRefs = useRef<Record<TabId, HTMLButtonElement | null>>({
    autopilot: null,
    setup: null,
    pipeline: null,
    immich: null,
    search: null,
    supervisor: null,
  });

  const showBanner = useCallback((text: string, error = false): void => {
    setBanner({ text, error });
  }, []);

  const applyRuntimeSnapshot = useCallback(
    (state: AppFullState): void => {
      if (state.preflight) setPreflight(state.preflight);
      if (state.tailscale) setTailscale(state.tailscale);
      setImmichHealthy(Boolean(state.immich_healthy));
      setAiEndpointLocal(state.ai_endpoint_local !== false);
      if (state.telemetry) setTelemetry(state.telemetry);
      setRunning(Boolean(state.running));
      setCrashRecovery(Boolean(state.crash_recovery));
      setBridgeUrl(state.bridge_url || "");
      setOffline(Boolean(state.offline));
      if (state.logs_by_channel) setLogsByChannel(state.logs_by_channel);
      if (state.facets?.years) setYears(state.facets.years);
      if (state.facets?.people) setPeopleList(state.facets.people);
      if (state.facets?.tags) setTopTags(state.facets.tags);
      if (typeof state.facets?.indexed === "number") setIndexedCount(state.facets.indexed);
      if (typeof state.facets?.videos_transcribed === "number") setVideosTranscribed(state.facets.videos_transcribed);
      const lastRes = state.last_job_result;
      if (lastRes?.channel === "storage" && !state.running && lastRes.method) {
        showBanner(
          lastRes.ok ? `Backup mirror completed (${lastRes.method}).` : lastRes.message || "Backup mirror failed.",
          !lastRes.ok
        );
      }
    },
    [showBanner]
  );

  const refreshState = useCallback(async (): Promise<void> => {
    const state = await callVaultPilotApi<AppFullState>("get_state", []);
    const incomingCfg = state.config || {};
    const nextTheme = (incomingCfg.ui_theme as ThemeMode) || "system";
    setThemeMode(nextTheme);
    applyThemeToDom(nextTheme);
    setConfig((prev: AppConfigState): AppConfigState => ({
      ...prev,
      ...incomingCfg,
      enable_whisper: incomingCfg.enable_whisper !== false,
      autopilot_include_immich: Boolean(incomingCfg.autopilot_include_immich),
      portable_mode: incomingCfg.portable_mode !== false,
    }));
    if (state.prompts) {
      setPrompts(state.prompts);
    }
    if (state.config_warning) {
      showBanner(
        `Your settings file could not be read, so defaults are in use. A copy of the old file is at ${state.config_warning}. Delete that copy to hide this message.`,
        true
      );
    }
    applyRuntimeSnapshot(state);
  }, [applyRuntimeSnapshot, showBanner]);

  const pollTelemetry = useCallback(async (): Promise<void> => {
    try {
      const state = await callVaultPilotApi<AppFullState>("get_state", []);
      applyRuntimeSnapshot(state);
    } catch {
      // Skip transient polling errors smoothly.
    }
  }, [applyRuntimeSnapshot]);

  useEffect(() => {
    window.VAULTPILOT_OFFLINE = { call: runOfflineSmokeCheck };
    window.VAULTPILOT = {
      ready: false,
      selfTest: (): Record<string, unknown> => {
        const tabs = document.querySelectorAll(".tab-btn");
        const findings: { severity: string; message: string }[] = [];
        if (tabs.length < 6) {
          findings.push({ severity: "error", message: "Missing navigation tabs" });
        }
        tabs.forEach((btn: Element): void => {
          const rect = btn.getBoundingClientRect();
          if (rect.height < 40 || rect.width < 40) {
            findings.push({ severity: "error", message: `Small touch target: ${btn.textContent || ""}` });
          }
        });
        return { ready: true, findings, tabs: tabs.length };
      },
    };
    void (async (): Promise<void> => {
      try {
        await refreshState();
      } catch {
        showBanner("Backend unavailable in static preview.", false);
      } finally {
        if (window.VAULTPILOT) window.VAULTPILOT.ready = true;
      }
    })();
  }, [refreshState, showBanner]);

  useEffect(() => {
    const id = window.setInterval((): void => {
      if (activeTab !== "search") {
        void pollTelemetry();
      }
    }, 2000);
    return (): void => window.clearInterval(id);
  }, [activeTab, pollTelemetry]);

  const updateConfig = (patch: Partial<AppConfigState>): void => {
    setConfig((prev: AppConfigState): AppConfigState => ({ ...prev, ...patch }));
  };

  const runSafe = useCallback(
    async (taskFn: () => Promise<void>, fallbackMsg: string = "Action failed."): Promise<void> => {
      try {
        await taskFn();
      } catch (err: unknown) {
        const msg = err instanceof Error ? err.message : fallbackMsg;
        showBanner(msg || fallbackMsg, true);
      }
    },
    [showBanner]
  );

  const handleBrowseFolder = async (field: "archive_dir" | "backup_dir" | "work_dir" | "immich_dir"): Promise<void> => {
    await runSafe(async (): Promise<void> => {
      const curVal = String(config[field] || "").trim();
      const res = await callVaultPilotApi<{ ok: boolean; path?: string; headless?: boolean; message?: string }>(
        "browse_folder",
        [curVal]
      );
      if (res.ok && res.path) {
        updateConfig({ [field]: res.path });
        showBanner("Folder selected.", false);
      } else if (res.headless) {
        showBanner(res.message || "Enter folder path directly.", false);
      }
    }, "Folder selection failed.");
  };

  const handleToggleTheme = async (): Promise<void> => {
    const next = THEME_ORDER[(THEME_ORDER.indexOf(themeMode) + 1) % THEME_ORDER.length];
    setThemeMode(next);
    applyThemeToDom(next);
    await runSafe(async (): Promise<void> => {
      await callVaultPilotApi("save_settings", [{ ui_theme: next }]);
    }, "Could not persist theme setting.");
  };

  const handleTabKeyDown = (ev: React.KeyboardEvent<HTMLButtonElement>, idx: number): void => {
    let nextIdx = -1;
    if (ev.key === "ArrowRight") nextIdx = (idx + 1) % TAB_ITEMS.length;
    else if (ev.key === "ArrowLeft") nextIdx = (idx - 1 + TAB_ITEMS.length) % TAB_ITEMS.length;
    else if (ev.key === "Home") nextIdx = 0;
    else if (ev.key === "End") nextIdx = TAB_ITEMS.length - 1;
    if (nextIdx >= 0) {
      ev.preventDefault();
      const targetTab = TAB_ITEMS[nextIdx].id;
      setActiveTab(targetTab);
      tabRefs.current[targetTab]?.focus();
    }
  };

  const runDryRun = async (channel: "autopilot" | "pipeline"): Promise<void> => {
    await runSafe(async (): Promise<void> => {
      const res = await callVaultPilotApi<{
        ok: boolean;
        message?: string;
        files_to_scan?: number;
        sidecars_to_create?: number;
        sidecars_to_merge?: number;
        sidecars_skipped_foreign?: number;
        estimated_by_stage?: { vlm?: number };
      }>("preview_dry_run", [config, channel]);
      if (res.ok) {
        const est = res.estimated_by_stage || {};
        setLogsByChannel((prev: Record<string, string[]>) => ({
          ...prev,
          [channel]: [
            "Dry Run Plan (no files modified):",
            `Files To Scan: ${res.files_to_scan || 0} | Audit/Dates/VLM Needed: ${est.vlm || 0}`,
            `Sidecars To Create: ${res.sidecars_to_create || 0} | Merge: ${res.sidecars_to_merge || 0} | Foreign Kept: ${res.sidecars_skipped_foreign || 0}`,
          ],
        }));
        showBanner(`Dry run: ${res.files_to_scan || 0} media files (${est.vlm || 0} needing VLM).`, false);
      } else {
        showBanner(res.message || "Dry run failed.", true);
      }
    }, "Dry run failed.");
  };

  const executeSearch = async (
    nextQuery: string = searchQuery,
    nextYear: string = yearFilter,
    nextType: string = typeFilter,
    nextPerson: string = personFilter,
    nextTag: string = tagFilter
  ): Promise<void> => {
    setSearching(true);
    setSearchError(false);
    try {
      const res = await callVaultPilotApi<{
        ok: boolean;
        count?: number;
        results?: SearchHit[];
        facets?: { indexed?: number; years?: string[]; people?: string[]; tags?: string[]; videos_transcribed?: number };
      }>("search_archive", [nextQuery.trim(), 60, nextYear, nextType, nextPerson, nextTag]);
      setSearchResults(res.results || []);
      setSearchCount(res.count || 0);
      if (typeof res.facets?.indexed === "number") setIndexedCount(res.facets.indexed);
      if (typeof res.facets?.videos_transcribed === "number") setVideosTranscribed(res.facets.videos_transcribed);
      if (res.facets?.years) setYears(res.facets.years);
      if (res.facets?.people) setPeopleList(res.facets.people);
      if (res.facets?.tags) setTopTags(res.facets.tags);
    } catch {
      setSearchError(true);
    } finally {
      setSearching(false);
    }
  };

  const handlePreparePortable = async (copyBinaries: boolean): Promise<void> => {
    await runSafe(async (): Promise<void> => {
      await callVaultPilotApi("save_settings", [config]);
      const res = await callVaultPilotApi<{
        ok: boolean;
        indexed_items?: number;
        copied_app_binaries?: boolean;
        message?: string;
      }>("prepare_portable_drive", [copyBinaries]);
      showBanner(
        res.ok
          ? `Portable viewer & launchers created (${res.indexed_items || 0} items${res.copied_app_binaries ? ", desktop app copied onto drive" : ""}).`
          : res.message || "Could not prepare portable drive.",
        !res.ok
      );
    }, "Could not prepare portable drive.");
  };

  const counts = telemetry?.counts || {};
  const totalCount = Number(counts.total || 0);
  const captionedCount = Number(counts.captioned || 0);
  const progressPct = totalCount > 0 ? Math.min(100, Math.round((captionedCount / totalCount) * 100)) : running ? 15 : 0;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <img src="logo.png" alt="VaultPilot logo" className="brand-logo" />
          <div>
            <h1>VaultPilot</h1>
            <p className="subtitle">Captions, transcripts and search for a local photo and video archive</p>
          </div>
        </div>
        <div className="topbar-badges">
          <span id="badge-gpu" className="pill">
            {preflight ? `GPU: ${preflight.gpu_name} (${preflight.vram_gb} GB)` : "GPU: Checking..."}
          </span>
          <span id="badge-ollama" className="pill">
            {preflight
              ? preflight.ollama_running
                ? `Ollama: Running (${preflight.vlm_model_ready ? "Model Ready" : "Model Pending"})`
                : "Ollama: Offline"
              : "Ollama: Checking..."}
          </span>
          <span id="badge-immich" className={`pill${immichHealthy ? " pill-safe" : ""}`}>
            {immichHealthy ? "Immich: Live" : "Immich: Stopped"}
          </span>
          <span id="badge-privacy" className={`pill ${aiEndpointLocal ? "pill-safe" : "pill-warn"}`}>
            {aiEndpointLocal ? "AI: on this machine" : "AI: remote Ollama host"}
          </span>
          <button
            type="button"
            id="theme.toggle"
            data-testid="theme.toggle"
            className="btn btn-secondary"
            aria-label="Switch color theme"
            onClick={(): void => {
              void handleToggleTheme();
            }}
          >
            <IconCrossfade
              active={themeMode === "light"}
              whenActive={
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <circle cx="12" cy="12" r="4" />
                  <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
                </svg>
              }
              whenIdle={
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
                </svg>
              }
              label="Theme icon"
            />
            <span id="theme-label">{`Theme: ${themeMode}`}</span>
          </button>
        </div>
      </header>

      <nav className="tab-bar" role="tablist" aria-label="VaultPilot sections">
        {TAB_ITEMS.map((tab, idx) => {
          const isSelected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(el: HTMLButtonElement | null): void => {
                tabRefs.current[tab.id] = el;
              }}
              type="button"
              id={`tabs.${tab.id}`}
              data-testid={`tabs.${tab.id}`}
              className={`tab-btn${isSelected ? " active" : ""}`}
              role="tab"
              aria-selected={isSelected}
              aria-controls={`tab-${tab.id}`}
              tabIndex={isSelected ? 0 : -1}
              onClick={(): void => setActiveTab(tab.id)}
              onKeyDown={(ev: React.KeyboardEvent<HTMLButtonElement>): void => handleTabKeyDown(ev, idx)}
            >
              {tab.label}
            </button>
          );
        })}
      </nav>

      <div
        id="status-banner"
        className={`status-banner${banner?.error ? " error" : ""}`}
        style={banner ? undefined : { display: "none" }}
        role="status"
        aria-live="polite"
      >
        {banner?.text || ""}
      </div>

      <div
        id="recovery-banner"
        className="recovery-banner"
        style={crashRecovery ? undefined : { display: "none" }}
      >
        <span>
          An earlier local AI job stopped unexpectedly before finishing cleanly. Resume where it left off or reset state.
        </span>
        <div className="btn-row">
          <button
            type="button"
            id="autopilot.resume_recovery"
            data-testid="autopilot.resume_recovery"
            className="btn btn-primary"
            onClick={(): void => {
              void runSafe(async (): Promise<void> => {
                const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("start_pipeline", [null, null]);
                showBanner(res.ok ? "Resuming interrupted run from checkpoint." : res.message || "Could not resume.", !res.ok);
              }, "Could not resume.");
            }}
          >
            Resume Interrupted Run
          </button>
          <button
            type="button"
            id="autopilot.reset_idle"
            data-testid="autopilot.reset_idle"
            className="btn btn-secondary"
            onClick={(): void => {
              if (!window.confirm("Reset pipeline state to idle?")) return;
              void runSafe(async (): Promise<void> => {
                await callVaultPilotApi("control_pipeline", ["reset_idle"]);
                showBanner("Pipeline state reset to idle.", false);
                await pollTelemetry();
              }, "Could not reset pipeline state.");
            }}
          >
            Reset Idle
          </button>
        </div>
      </div>

      <main className="content-area">
        {activeTab === "autopilot" && (
          <section id="tab-autopilot" className="panel active" role="tabpanel">
            <AutopilotTab
              config={config}
              preflight={preflight}
              tailscale={tailscale}
              immichHealthy={immichHealthy}
              running={running}
              progressPct={progressPct}
              logs={logsByChannel.autopilot || []}
              allowSystem={allowSystem}
              onAllowSystemChange={setAllowSystem}
              onUpdateConfig={updateConfig}
              onBrowseFolder={(f): void => {
                void handleBrowseFolder(f);
              }}
              onStartAutopilot={(): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("start_autopilot", [
                    config,
                    allowSystem,
                    config.autopilot_include_immich,
                    config.auto_mirror_backup,
                    true,
                  ]);
                  showBanner(res.ok ? "Complete 1-Click Autopilot started." : res.message || "Could not start Autopilot.", !res.ok);
                }, "Could not start Autopilot.");
              }}
              onSyncDiffs={(): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [config]);
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("start_diff_sync", [
                    "autopilot",
                    config.auto_mirror_backup,
                    true,
                  ]);
                  showBanner(res.ok ? "Incremental diff sync started." : res.message || "Could not start diff sync.", !res.ok);
                }, "Could not start diff sync.");
              }}
              onDryRun={(): void => {
                void runDryRun("autopilot");
              }}
              onExportPortable={(): void => {
                void handlePreparePortable(false);
              }}
              onControl={(action): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("control_pipeline", [action]);
                  showBanner(`Pipeline action requested: ${action}.`, false);
                }, "Pipeline control failed.");
              }}
            />
          </section>
        )}

        {activeTab === "setup" && (
          <section id="tab-setup" className="panel active" role="tabpanel">
            <SetupTab
              config={config}
              preflight={preflight}
              logs={logsByChannel.setup || []}
              allowSystem={allowSystem}
              lockingConfig={lockingConfig}
              onAllowSystemChange={setAllowSystem}
              onUpdateConfig={updateConfig}
              onBrowseFolder={(f): void => {
                void handleBrowseFolder(f);
              }}
              onSaveSettings={(): void => {
                void runSafe(async (): Promise<void> => {
                  setLockingConfig(true);
                  try {
                    const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("save_settings", [config]);
                    showBanner(res.ok ? "Settings saved." : res.message || "Failed to save settings.", !res.ok);
                    await refreshState();
                  } finally {
                    setLockingConfig(false);
                  }
                }, "Failed to save settings.");
              }}
              onApplyRecommended={(): void => {
                void runSafe(async (): Promise<void> => {
                  setLockingConfig(true);
                  try {
                    const res = await callVaultPilotApi<{ ok: boolean; config?: AppConfigState }>("apply_hardware_defaults", []);
                    showBanner(
                      res.ok && res.config
                        ? `Applied GPU recommendations: ${res.config.vlm_model} + ${res.config.whisper_model}.`
                        : "Failed to apply.",
                      !res.ok
                    );
                    await refreshState();
                  } finally {
                    setLockingConfig(false);
                  }
                }, "Failed to apply recommendations.");
              }}
              onRefreshPreflight={(): void => {
                void runSafe(refreshState, "Refresh failed.");
              }}
              onInstallTool={(tool, requiresConfirm): void => {
                if (requiresConfirm && !allowSystem) {
                  showBanner(`Enable 'Allow system-level installs' checkbox to install ${tool}.`, true);
                  return;
                }
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("install_tool", [tool, allowSystem]);
                  showBanner(res.ok ? `Installing ${tool} in background...` : res.message || "Install skipped.", !res.ok);
                }, "Install failed.");
              }}
              onAutoSetup={(): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [config]);
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("start_auto_setup", [allowSystem]);
                  showBanner(res.ok ? "Auto-setup and model pull started." : res.message || "Could not start setup.", !res.ok);
                }, "Could not start setup.");
              }}
            />
          </section>
        )}

        {activeTab === "pipeline" && (
          <section id="tab-pipeline" className="panel active" role="tabpanel">
            <PipelineTab
              telemetry={telemetry}
              running={running}
              logs={logsByChannel.pipeline || []}
              onRunAll={(): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [config]);
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("start_pipeline", [null, null]);
                  showBanner(res.ok ? "Pipeline started." : res.message || "Could not start.", !res.ok);
                }, "Could not start pipeline.");
              }}
              onRunDiffs={(): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [config]);
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("start_diff_sync", ["pipeline", false, true]);
                  showBanner(res.ok ? "Diff sync started." : res.message || "Could not start diff sync.", !res.ok);
                }, "Could not start diff sync.");
              }}
              onDryRun={(): void => {
                void runDryRun("pipeline");
              }}
              onUndoSidecars={(): void => {
                if (!window.confirm("Remove VaultPilot XMP sidecars? Foreign XMP files stay untouched.")) return;
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{
                    ok: boolean;
                    message?: string;
                    xmp_removed?: number;
                    srt_removed?: number;
                    foreign_skipped?: number;
                  }>("remove_sidecars", [false]);
                  if (res.ok) {
                    const total = (res.xmp_removed || 0) + (res.srt_removed || 0);
                    setLogsByChannel((prev) => ({
                      ...prev,
                      pipeline: [
                        `Removed ${res.xmp_removed || 0} .xmp and ${res.srt_removed || 0} .srt file(s); kept ${res.foreign_skipped || 0} foreign sidecar(s).`,
                      ],
                    }));
                    showBanner(`Removed ${total} VaultPilot sidecar(s).`, false);
                    await pollTelemetry();
                  } else {
                    showBanner(res.message || "Sidecar removal failed.", true);
                  }
                }, "Sidecar removal failed.");
              }}
              onControl={(action): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ control?: { cleared_errors?: number } }>("control_pipeline", [action]);
                  if (action === "retry_errors") {
                    const cleared = res.control?.cleared_errors || 0;
                    showBanner(`Cleared ${cleared} retryable error(s). Click Run Full Pipeline to re-process.`, false);
                  } else {
                    showBanner(`Pipeline ${action} requested.`, false);
                  }
                }, "Pipeline control failed.");
              }}
            />
          </section>
        )}

        {activeTab === "immich" && (
          <section id="tab-immich" className="panel active" role="tabpanel">
            <ImmichDrivesTab
              config={config}
              tailscale={tailscale}
              immichHealthy={immichHealthy}
              immichStatusOverride={immichStatusOverride}
              storageHealth={storageHealth}
              logs={logsByChannel.storage || []}
              onUpdateConfig={updateConfig}
              onBrowseFolder={(f): void => {
                void handleBrowseFolder(f);
              }}
              onGenerateCompose={(): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [config]);
                  const res = await callVaultPilotApi<{
                    ok: boolean;
                    message?: string;
                    files?: { compose_file: string; mount: string; access_mode: string };
                  }>("setup_immich", [false]);
                  if (res.ok && res.files) {
                    setImmichStatusOverride(`Generated ${res.files.compose_file} (${res.files.mount}, mode: ${res.files.access_mode}).`);
                    showBanner("Immich compose generated.", false);
                  } else {
                    setImmichStatusOverride(res.message || "Failed.");
                    showBanner(res.message || "Failed.", true);
                  }
                }, "Compose generation failed.");
              }}
              onStartStack={(): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [config]);
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("setup_immich", [true]);
                  showBanner(res.ok ? "Starting Immich containers in background..." : res.message || "Immich start failed.", !res.ok);
                }, "Immich start failed.");
              }}
              onPublishTailscale={(): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean; tailnet_url?: string; message?: string }>("enable_tailscale", []);
                  setImmichStatusOverride(
                    res.ok ? `Tailscale HTTPS active at ${res.tailnet_url || ""}` : res.message || "Tailscale publish pending."
                  );
                  showBanner(
                    res.ok ? `Published on Tailnet: ${res.tailnet_url || ""}` : res.message || "Tailscale publish pending.",
                    !res.ok
                  );
                }, "Tailscale publish failed.");
              }}
              onInspectDrives={(): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<StorageHealthReport>("inspect_storage", [config.archive_dir.trim()]);
                  setStorageHealth(res);
                  showBanner(`Inspected ${res.filesystem || "storage"} (${res.free_gb || 0} GB free).`, false);
                }, "Storage inspection failed.");
              }}
              onExportPortable={(copyBinaries): void => {
                void handlePreparePortable(copyBinaries);
              }}
              onMirrorBackup={(verifyHashes): void => {
                void runSafe(async (): Promise<void> => {
                  await callVaultPilotApi("save_settings", [{ backup_dir: config.backup_dir.trim() }]);
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("mirror_backup", [
                    config.backup_dir.trim(),
                    verifyHashes,
                  ]);
                  showBanner(res.ok ? "Backup mirror started in background..." : res.message || "Mirror failed.", !res.ok);
                }, "Mirror failed.");
              }}
              onVerifyBackup={(): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("verify_backup", [
                    config.backup_dir.trim(),
                    false,
                  ]);
                  showBanner(res.ok ? "Backup SHA-256 verification started in background..." : res.message || "Verification failed.", !res.ok);
                  await pollTelemetry();
                }, "Verification failed.");
              }}
              onFormatPreview={(drive, fs, label): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{
                    ok: boolean;
                    confirm_token?: string;
                    cmd?: string[];
                    message?: string;
                  }>("format_drive", [drive.trim(), fs, label.trim(), "", false]);
                  if (res.ok && res.confirm_token && res.cmd) {
                    setLogsByChannel((prev) => ({
                      ...prev,
                      storage: [
                        "Format Preview:",
                        `Command: ${res.cmd?.join(" ")}`,
                        `Required Confirm Token: ${res.confirm_token}`,
                      ],
                    }));
                    showBanner(`Preview ready. Type '${res.confirm_token}' and check confirm to format.`, false);
                  } else {
                    showBanner(res.message || "Format blocked.", true);
                  }
                }, "Format preview failed.");
              }}
              onFormatExecute={(drive, fs, label, token, confirmed): void => {
                if (!confirmed || !token.trim()) {
                  showBanner("Preview first, check confirm box, and enter the exact confirmation token.", true);
                  return;
                }
                if (!window.confirm(`Permanently erase ${drive.trim()} and format as ${fs.toUpperCase()}?`)) return;
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("format_drive", [
                    drive.trim(),
                    fs,
                    label.trim(),
                    token.trim(),
                    true,
                  ]);
                  setLogsByChannel((prev) => ({ ...prev, storage: [JSON.stringify(res, null, 2)] }));
                  showBanner(res.ok ? "Volume formatted cleanly." : res.message || "Format failed.", !res.ok);
                }, "Format failed.");
              }}
            />
          </section>
        )}

        {activeTab === "search" && (
          <section id="tab-search" className="panel active" role="tabpanel">
            <SearchTab
              query={searchQuery}
              yearFilter={yearFilter}
              typeFilter={typeFilter}
              personFilter={personFilter}
              tagFilter={tagFilter}
              years={years}
              peopleList={peopleList}
              topTags={topTags}
              indexedCount={indexedCount}
              videosTranscribed={videosTranscribed}
              searching={searching}
              results={searchResults}
              searchCount={searchCount}
              searchError={searchError}
              activeDetail={activeDetail}
              offline={offline}
              onQueryChange={setSearchQuery}
              onYearChange={(val): void => {
                setYearFilter(val);
                void executeSearch(searchQuery, val, typeFilter, personFilter, tagFilter);
              }}
              onTypeChange={(val): void => {
                setTypeFilter(val);
                void executeSearch(searchQuery, yearFilter, val, personFilter, tagFilter);
              }}
              onPersonChange={(val): void => {
                setPersonFilter(val);
                void executeSearch(searchQuery, yearFilter, typeFilter, val, tagFilter);
              }}
              onTagChange={(val): void => {
                setTagFilter(val);
                void executeSearch(searchQuery, yearFilter, typeFilter, personFilter, val);
              }}
              onSubmitSearch={(): void => {
                void executeSearch();
              }}
              onInspectItem={(rel): void => {
                void runSafe(async (): Promise<void> => {
                  const detailRes = await callVaultPilotApi<{ ok: boolean; item?: MediaDetailItem; message?: string }>(
                    "get_media_detail",
                    [rel]
                  );
                  if (detailRes.ok && detailRes.item) {
                    setActiveDetail(detailRes.item);
                  } else {
                    showBanner(detailRes.message || "Could not load item metadata.", true);
                  }
                }, "Could not load item metadata.");
              }}
              onCloseInspector={(): void => setActiveDetail(null)}
              onSaveMetadata={async (relPath, patch): Promise<void> => {
                await runSafe(async (): Promise<void> => {
                  const saveRes = await callVaultPilotApi<{
                    ok: boolean;
                    item?: MediaDetailItem;
                    facets?: { years?: string[]; indexed?: number; people?: string[]; tags?: string[]; videos_transcribed?: number };
                    message?: string;
                  }>("update_item_metadata", [relPath, patch]);
                  if (saveRes.ok && saveRes.item) {
                    setActiveDetail(saveRes.item);
                    if (saveRes.facets?.people) setPeopleList(saveRes.facets.people);
                    if (saveRes.facets?.tags) setTopTags(saveRes.facets.tags);
                    showBanner("Saved metadata edits and updated .xmp sidecar.", false);
                    await executeSearch();
                  } else {
                    showBanner(saveRes.message || "Could not save metadata.", true);
                  }
                }, "Could not save metadata.");
              }}
              onOpenLocation={(rel): void => {
                void (async (): Promise<void> => {
                  const openRes = await callVaultPilotApi<{ ok: boolean; message?: string }>("open_media_location", [rel]);
                  if (!openRes.ok) showBanner(openRes.message || "Could not open folder.", true);
                })();
              }}
            />
          </section>
        )}

        {activeTab === "supervisor" && (
          <section id="tab-supervisor" className="panel active" role="tabpanel">
            <SupervisorTab
              prompts={prompts}
              telemetry={telemetry}
              bridgeUrl={bridgeUrl}
              offline={offline}
              onPromptsChange={(patch): void => setPrompts((prev) => ({ ...prev, ...patch }))}
              onSavePrompts={(): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean; message?: string }>("save_prompt_templates", [
                    prompts.system_prompt,
                    prompts.user_prompt,
                    "1",
                  ]);
                  showBanner(res.ok ? "Prompts validated and saved." : res.message || "Prompt save failed.", !res.ok);
                }, "Prompt save failed.");
              }}
              onResetPrompts={(): void => {
                if (!window.confirm("Restore prompt templates to defaults?")) return;
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ ok: boolean } & PromptTemplates>("reset_prompt_templates", []);
                  if (res.ok) {
                    setPrompts({
                      version: res.version || "1",
                      system_prompt: res.system_prompt || "",
                      user_prompt: res.user_prompt || "",
                    });
                    showBanner("Prompt templates restored to defaults.", false);
                  }
                }, "Prompt reset failed.");
              }}
              onToggleBridge={(): void => {
                void runSafe(async (): Promise<void> => {
                  const res = await callVaultPilotApi<{ running?: boolean; bridge_url?: string }>("toggle_supervisor_bridge", [8765]);
                  showBanner(
                    res.running ? `Airgap HTTP bridge active at ${res.bridge_url || ""}` : "Airgap HTTP bridge stopped.",
                    false
                  );
                  await refreshState();
                }, "Airgap bridge toggle failed.");
              }}
              onRemoteHostSaved={(msg): void => {
                showBanner(msg, false);
                void (async (): Promise<void> => {
                  try {
                    await refreshState();
                  } catch {
                    showBanner("Companion host unreachable; check URL and session token.", true);
                  }
                })();
              }}
            />
          </section>
        )}
      </main>
    </div>
  );
};
