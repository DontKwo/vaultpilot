(function () {
  "use strict";

  function byId(id) {
    return document.getElementById(id);
  }

  async function callApi(method, params) {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api[method] === "function") {
      return await window.pywebview.api[method](...(params || []));
    }
    const resp = await fetch("/api/" + method, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ params: params || [] })
    });
    return await resp.json();
  }

  function showBanner(msg, isError) {
    const el = byId("status-banner");
    el.textContent = msg;
    el.classList.remove("hidden", "error");
    if (isError) {
      el.classList.add("error");
    }
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === "tab-" + tabName);
    });
  }

  async function pickFolderInto(inputId) {
    const res = await callApi("browse_folder", [byId(inputId).value.trim()]);
    if (res.ok && res.path) {
      byId(inputId).value = res.path;
      showBanner("Folder selected.", false);
    } else if (res.headless) {
      showBanner(res.message || "Enter folder path directly.", false);
    }
  }

  function renderTools(preflight) {
    byId("badge-gpu").textContent = `GPU: ${preflight.gpu_name} (${preflight.vram_gb} GB)`;
    const ollamaText = preflight.ollama_running
      ? `Ollama: Running (${preflight.vlm_model_ready ? "Model Ready" : "Model Pending"})`
      : "Ollama: Offline";
    byId("badge-ollama").textContent = ollamaText;
    byId("tier-recommendation").textContent = preflight.recommended.tier_note;

    const list = byId("tools-list");
    list.replaceChildren();
    const tools = preflight.tools || {};
    const planMap = {};
    (preflight.install_plan || []).forEach((s) => { planMap[s.tool] = s; });

    Object.keys(tools).forEach((name) => {
      const row = document.createElement("div");
      row.className = "tool-row";
      const ok = Boolean(tools[name].present);
      const label = document.createElement("span");
      label.textContent = `${name}: ${ok ? "Ready" : "Missing"}`;
      row.appendChild(label);

      if (!ok && planMap[name]) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary";
        const tid = `setup.install_${name.replace(/[^a-z0-9_]/gi, "_")}`;
        btn.id = tid;
        btn.dataset.testid = tid;
        btn.textContent = planMap[name].requires_confirm ? "Install (System)" : "Install";
        btn.addEventListener("click", async () => {
          const allowSys = byId("setup.confirm_system").checked;
          if (planMap[name].requires_confirm && !allowSys) {
            showBanner(`Enable 'Allow system-level installs' checkbox to install ${name}.`, true);
            return;
          }
          showBanner(`Installing ${name}...`, false);
          const res = await callApi("install_tool", [name, allowSys]);
          showBanner(res.ok ? `${name} installed.` : `Install issue: ${res.stderr || res.message || "failed"}`, !res.ok);
          await refreshState();
        });
        row.appendChild(btn);
      }
      list.appendChild(row);
    });
  }

  function renderStorage(health) {
    const warnEl = byId("storage-warnings");
    const warnings = health.warnings || [];
    if (warnings.length) {
      warnEl.textContent = warnings.join(" ");
      warnEl.classList.remove("hidden");
    } else {
      warnEl.classList.add("hidden");
    }
    byId("storage-drives").textContent = JSON.stringify(health, null, 2);
  }

  function applyTelemetryAndLogs(state) {
    if (state.preflight) {
      renderTools(state.preflight);
    }
    const tel = state.telemetry || {};
    const counts = tel.counts || {};
    byId("st-total").textContent = counts.total || 0;
    byId("st-dated").textContent = counts.dated || 0;
    byId("st-transcribed").textContent = counts.transcribed || 0;
    byId("st-captioned").textContent = counts.captioned || 0;
    byId("st-xmp").textContent = counts.xmp_written || 0;
    byId("st-stage").textContent = tel.stage || "idle";
    byId("supervisor-json").textContent = JSON.stringify(tel, null, 2);

    if (state.bridge_url) {
      byId("supervisor.toggle_bridge").textContent = "Stop Airgap HTTP Bridge";
      byId("supervisor-bridge-info").textContent = `Active at ${state.bridge_url} (zero media/path endpoints).`;
    } else {
      byId("supervisor.toggle_bridge").textContent = "Start Airgap HTTP Bridge";
    }

    if ((state.logs || []).length) {
      const logText = state.logs.join("\n");
      byId("pipeline-logs").textContent = logText;
      byId("setup-logs").textContent = logText;
    }
  }

  async function pollLogs() {
    const state = await callApi("get_state", []);
    applyTelemetryAndLogs(state);
  }

  async function refreshState() {
    const state = await callApi("get_state", []);
    const cfg = state.config || {};
    byId("setup.source_mode").value = cfg.source_mode || "local";
    byId("setup.rclone_remote").value = cfg.rclone_remote || "";
    byId("setup.archive_dir").value = cfg.archive_dir || "";
    byId("setup.work_dir").value = cfg.work_dir || "";
    byId("immich.compose_dir").value = cfg.immich_dir || "";
    byId("immich.access_mode").value = cfg.immich_access_mode || "tailscale";
    byId("immich.domain").value = cfg.immich_domain || "";
    byId("storage.backup_dir").value = cfg.backup_dir || "";
    byId("setup.vlm_model").value = cfg.vlm_model || "qwen3-vl:4b";
    byId("setup.whisper_model").value = cfg.whisper_model || "large-v3-turbo";
    byId("setup.enable_whisper").checked = cfg.enable_whisper !== false;
    byId("setup.enable_lossless").checked = Boolean(cfg.enable_lossless_jpeg);
    byId("rclone-remote-wrap").classList.toggle("hidden", (cfg.source_mode || "local") !== "rclone");
    byId("immich-domain-wrap").classList.toggle("hidden", (cfg.immich_access_mode || "tailscale") !== "caddy");

    applyTelemetryAndLogs(state);
    const prompts = state.prompts || {};
    if (!byId("supervisor.prompt_system").matches(":focus")) {
      byId("supervisor.prompt_system").value = prompts.system_prompt || "";
    }
    if (!byId("supervisor.prompt_user").matches(":focus")) {
      byId("supervisor.prompt_user").value = prompts.user_prompt || "";
    }
  }

  function wireEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    byId("setup.source_mode").addEventListener("change", (ev) => {
      byId("rclone-remote-wrap").classList.toggle("hidden", ev.target.value !== "rclone");
    });
    byId("immich.access_mode").addEventListener("change", (ev) => {
      byId("immich-domain-wrap").classList.toggle("hidden", ev.target.value !== "caddy");
    });
    byId("setup.browse_archive").addEventListener("click", () => pickFolderInto("setup.archive_dir"));
    byId("setup.browse_work").addEventListener("click", () => pickFolderInto("setup.work_dir"));
    byId("immich.browse_compose").addEventListener("click", () => pickFolderInto("immich.compose_dir"));
    byId("storage.browse_backup").addEventListener("click", () => pickFolderInto("storage.backup_dir"));

    byId("setup.save_config").addEventListener("click", async () => {
      const payload = {
        source_mode: byId("setup.source_mode").value,
        rclone_remote: byId("setup.rclone_remote").value.trim(),
        archive_dir: byId("setup.archive_dir").value.trim(),
        work_dir: byId("setup.work_dir").value.trim(),
        immich_dir: byId("immich.compose_dir").value.trim(),
        immich_access_mode: byId("immich.access_mode").value,
        immich_domain: byId("immich.domain").value.trim(),
        backup_dir: byId("storage.backup_dir").value.trim(),
        vlm_model: byId("setup.vlm_model").value.trim(),
        whisper_model: byId("setup.whisper_model").value.trim(),
        enable_whisper: byId("setup.enable_whisper").checked,
        enable_lossless_jpeg: byId("setup.enable_lossless").checked
      };
      const res = await callApi("save_settings", [payload]);
      showBanner(res.ok ? "Settings saved." : "Failed to save settings.", !res.ok);
      await refreshState();
    });
    byId("setup.refresh_preflight").addEventListener("click", refreshState);
    byId("setup.auto_setup").addEventListener("click", async () => {
      const allowSys = byId("setup.confirm_system").checked;
      const res = await callApi("start_auto_setup", [allowSys]);
      showBanner(res.ok ? "Auto-setup and model pull started." : (res.message || "Could not start setup."), !res.ok);
    });

    byId("pipeline.run_all").addEventListener("click", async () => {
      const res = await callApi("start_pipeline", [null, false]);
      showBanner(res.ok ? "Pipeline started." : (res.message || "Could not start."), !res.ok);
    });
    byId("pipeline.pause").addEventListener("click", () => callApi("control_pipeline", ["pause"]));
    byId("pipeline.resume").addEventListener("click", () => callApi("control_pipeline", ["resume"]));
    byId("pipeline.stop").addEventListener("click", () => callApi("control_pipeline", ["stop"]));

    byId("immich.generate_compose").addEventListener("click", async () => {
      await callApi("save_settings", [{
        immich_dir: byId("immich.compose_dir").value.trim(),
        immich_access_mode: byId("immich.access_mode").value,
        immich_domain: byId("immich.domain").value.trim()
      }]);
      const res = await callApi("setup_immich", [false]);
      byId("immich-output").textContent = JSON.stringify(res, null, 2);
      showBanner(res.ok ? "Immich compose generated." : res.message, !res.ok);
    });
    byId("immich.start_stack").addEventListener("click", async () => {
      await callApi("save_settings", [{
        immich_dir: byId("immich.compose_dir").value.trim(),
        immich_access_mode: byId("immich.access_mode").value,
        immich_domain: byId("immich.domain").value.trim()
      }]);
      const res = await callApi("setup_immich", [true]);
      byId("immich-output").textContent = JSON.stringify(res, null, 2);
      showBanner(res.ok ? "Immich started." : (res.message || "Immich start failed."), !res.ok);
    });
    byId("immich.tailscale_serve").addEventListener("click", async () => {
      const res = await callApi("enable_tailscale", []);
      byId("immich-output").textContent = JSON.stringify(res, null, 2);
      showBanner(res.ok ? `Published on Tailnet: ${res.tailnet_url}` : (res.message || "Tailscale publish pending."), !res.ok);
    });

    byId("storage.refresh_drives").addEventListener("click", async () => {
      const res = await callApi("inspect_storage", [byId("setup.archive_dir").value.trim()]);
      renderStorage(res);
      showBanner("Drive health inspected.", false);
    });
    byId("storage.mirror_btn").addEventListener("click", async () => {
      const backupDir = byId("storage.backup_dir").value.trim();
      const verify = byId("storage.verify_mirror").checked;
      await callApi("save_settings", [{ backup_dir: backupDir }]);
      const res = await callApi("mirror_backup", [backupDir, verify]);
      byId("storage-drives").textContent = JSON.stringify(res, null, 2);
      showBanner(res.ok ? "Backup mirror completed." : (res.message || "Mirror failed."), !res.ok);
    });
    byId("storage.format_btn").addEventListener("click", async () => {
      const drive = byId("storage.format_drive").value.trim();
      const fs = byId("storage.format_fs").value;
      const label = byId("storage.format_label").value.trim();
      const token = byId("storage.format_token").value.trim();
      const execute = Boolean(token) && byId("storage.format_confirm").checked;
      const res = await callApi("format_drive", [drive, fs, label, token, execute]);
      byId("storage-drives").textContent = JSON.stringify(res, null, 2);
      showBanner(res.ok ? (execute ? "Volume formatted." : "Format preview ready.") : (res.message || "Format blocked."), !res.ok);
    });

    byId("search.submit_btn").addEventListener("click", async () => {
      const query = byId("search.query_input").value.trim();
      const res = await callApi("search_archive", [query, 40]);
      const box = byId("search-results");
      box.replaceChildren();
      if (!res.results || !res.results.length) {
        const emptyEl = document.createElement("p");
        emptyEl.className = "empty-state";
        emptyEl.textContent = "No matching files indexed yet.";
        box.appendChild(emptyEl);
        return;
      }
      res.results.forEach((item) => {
        const card = document.createElement("div");
        card.className = "result-card";
        const title = document.createElement("strong");
        title.textContent = item.rel_path || "";
        const meta = document.createElement("div");
        meta.className = "hint";
        meta.textContent = `${item.year || ""}-${item.month || ""}-${item.day || ""} | People: ${item.people || "none"}`;
        const body = document.createElement("div");
        body.textContent = item.summary || "";
        card.appendChild(title);
        card.appendChild(meta);
        card.appendChild(body);
        box.appendChild(card);
      });
    });

    byId("supervisor.save_prompts").addEventListener("click", async () => {
      try {
        const res = await callApi("save_prompt_templates", [
          byId("supervisor.prompt_system").value,
          byId("supervisor.prompt_user").value,
          "1"
        ]);
        showBanner(res.ok ? "Prompts validated and saved." : "Prompt save failed.", !res.ok);
      } catch (err) {
        showBanner(String(err), true);
      }
    });
    byId("supervisor.toggle_bridge").addEventListener("click", async () => {
      const res = await callApi("toggle_supervisor_bridge", [8765]);
      showBanner(res.running ? `Airgap HTTP bridge active at ${res.bridge_url}` : "Airgap HTTP bridge stopped.", false);
      await refreshState();
    });
  }

  function runSelfTest() {
    const findings = [];
    const tabs = document.querySelectorAll(".tab-btn");
    if (tabs.length < 5) {
      findings.push({ severity: "error", message: "Missing navigation tabs" });
    }
    tabs.forEach((btn) => {
      const rect = btn.getBoundingClientRect();
      if (rect.height < 40 || rect.width < 40) {
        findings.push({ severity: "error", message: `Small touch target: ${btn.textContent}` });
      }
    });
    return { ready: true, findings: findings, tabs: tabs.length };
  }

  window.VAULTPILOT = { ready: false, selfTest: runSelfTest };

  window.addEventListener("DOMContentLoaded", async () => {
    wireEvents();
    try {
      await refreshState();
    } catch (_err) {
      showBanner("Backend unavailable in static preview.", false);
    }
    window.VAULTPILOT.ready = true;
    setInterval(() => {
      if (byId("tab-setup").classList.contains("active") || byId("tab-pipeline").classList.contains("active") || byId("tab-supervisor").classList.contains("active")) {
        pollLogs().catch(() => {});
      }
    }, 3000);
  });
})();
