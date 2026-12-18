(function () {
  "use strict";

  const THEME_STORE_KEY = "vaultpilot.ui_theme.v1";

  const SAMPLE_ARCHIVE = [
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

  const DEFAULT_PREFLIGHT = {
    gpu_name: "Browser Client Session",
    vram_gb: 0,
    ollama_running: false,
    vlm_model_ready: false,
    recommended: {
      tier_note: "Live Web and Android mode ready for archive search and prompt tuning.",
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
  };

  function getSavedTheme() {
    try {
      return window.localStorage.getItem(THEME_STORE_KEY) || "system";
    } catch (_err) {
      return "system";
    }
  }

  function saveThemeOnly(mode) {
    try {
      window.localStorage.setItem(THEME_STORE_KEY, String(mode || "system"));
    } catch (_err) {
      return;
    }
  }

  window.VAULTPILOT_OFFLINE = {
    async call(method, params) {
      const args = Array.isArray(params) ? params : [];
      if (method === "get_state") {
        return {
          ok: true,
          config: {
            source_mode: "local",
            archive_dir: "sample-archive",
            work_dir: ".vaultpilot/work",
            vlm_model: "qwen3-vl:4b",
            whisper_model: "large-v3-turbo",
            caption_language: "en",
            ui_theme: getSavedTheme()
          },
          preflight: DEFAULT_PREFLIGHT,
          stats: { total: 2, dated: 2, transcribed: 1, captioned: 2, xmp: 2, active_stage: "idle" },
          immich: { running: false, local_url: "", tailnet_url: "" },
          supervisor: { active: false, sanitized_only: true, indexed_count: 2 }
        };
      }
      if (method === "run_preflight") {
        return { ok: true, preflight: DEFAULT_PREFLIGHT };
      }
      if (method === "save_settings") {
        const cfg = args[0] || {};
        if (cfg.ui_theme) saveThemeOnly(cfg.ui_theme);
        return { ok: true, message: "Preferences updated in client session." };
      }
      if (method === "search_archive") {
        const query = String(args[0] || "").trim().toLowerCase();
        const yearFilter = args[2] ? Number(args[2]) : null;
        const typeFilter = String(args[3] || "");
        const matched = SAMPLE_ARCHIVE.filter(function (row) {
          if (yearFilter && row.year !== yearFilter) return false;
          if (typeFilter && row.media_type !== typeFilter) return false;
          if (!query) return true;
          const hay = [row.rel_path, row.summary, row.tags, row.people, row.transcript_snippet].join(" ").toLowerCase();
          return query.split(/\s+/).every(function (tok) { return hay.includes(tok); });
        });
        return { ok: true, count: matched.length, results: matched, facets: { indexed: SAMPLE_ARCHIVE.length, years: [2024, 2023] } };
      }
      if (method === "browse_folder") {
        return { ok: false, headless: true, message: "Folder browsing runs on the VaultPilot desktop app (Windows/macOS/Linux)." };
      }
      if (method === "save_prompts" || method === "save_prompt_templates") {
        return { ok: true, message: "Prompts validated and saved in client preview." };
      }
      return { ok: true, offline: true, message: "Desktop worker features run on local Windows/macOS/Linux VaultPilot hosts." };
    }
  };
})();
