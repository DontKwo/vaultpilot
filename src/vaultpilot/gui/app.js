(function () {
  "use strict";

  const IMMICH_LOCAL_URL = "http://localhost:2283"; // noqa: 26

  function byId(id) {
    return document.getElementById(id);
  }

  const THEME_ORDER = ["system", "light", "dark"];
  let themeMode = "system";

  function applyTheme(mode) {
    themeMode = THEME_ORDER.includes(mode) ? mode : "system";
    const systemLight = window.matchMedia("(prefers-color-scheme: light)").matches;
    const resolved = themeMode === "system" ? (systemLight ? "light" : "dark") : themeMode;
    document.documentElement.dataset.theme = resolved;
    const labelEl = byId("theme-label");
    if (labelEl) {
      labelEl.textContent = `Theme: ${themeMode}`;
    } else {
      byId("theme.toggle").textContent = `Theme: ${themeMode}`;
    }
  }

  let pendingCount = 0;

  function setPending(flag) {
    pendingCount = Math.max(0, pendingCount + (flag ? 1 : -1));
    document.body.classList.toggle("is-pending", pendingCount > 0);
  }

  async function callApi(method, params) {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api[method] === "function") {
      return await window.pywebview.api[method](...(params || []));
    }
    const tokenEl = document.querySelector('meta[name="vaultpilot-token"]');
    const apiToken = tokenEl ? String(tokenEl.getAttribute("content") || "") : "";
    const isFileOrAssetOrigin = !window.location.protocol.startsWith("http") || window.location.hostname === "dontkwo.github.io" || window.location.hostname === "appassets.androidplatform.net";
    if (isFileOrAssetOrigin && window.VAULTPILOT_OFFLINE) {
      return await window.VAULTPILOT_OFFLINE.call(method, params);
    }
    setPending(true);
    try {
      const headers = { "Content-Type": "application/json" };
      if (apiToken) {
        headers["X-VaultPilot-Token"] = apiToken;
      }
      const resp = await fetch("/api/" + method, {
        method: "POST",
        headers: headers,
        body: JSON.stringify({ params: params || [] })
      });
      if (!resp.ok) {
        if (resp.status === 404 && window.VAULTPILOT_OFFLINE) {
          return await window.VAULTPILOT_OFFLINE.call(method, params);
        }
        const errText = await resp.text();
        throw new Error(errText || ("HTTP " + resp.status));
      }
      return await resp.json();
    } catch (err) {
      if (window.VAULTPILOT_OFFLINE) {
        return await window.VAULTPILOT_OFFLINE.call(method, params);
      }
      showBanner("Request failed: " + (err && err.message ? err.message : String(err)), true);
      throw err;
    } finally {
      setPending(false);
    }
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
      btn.setAttribute("tabindex", active ? "0" : "-1");
    });
    document.querySelectorAll(".panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === "tab-" + tabName);
    });
  }

  function setInputUnlessFocused(id, value) {
    const el = byId(id);
    if (el && !el.matches(":focus")) {
      el.value = value;
    }
  }

  function appendScrollLog(elId, lines) {
    const el = byId(elId);
    if (!el || !lines || !lines.length) {
      return;
    }
    el.textContent = lines.join("\n");
    el.scrollTop = el.scrollHeight;
  }

  async function pickFolderInto(inputId, mirrorId) {
    const cur = byId(inputId).value.trim();
    const res = await callApi("browse_folder", [cur]);
    if (res.ok && res.path) {
      byId(inputId).value = res.path;
      if (mirrorId && byId(mirrorId)) {
        byId(mirrorId).value = res.path;
      }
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
    byId("autopilot-tier-note").textContent = `${preflight.recommended.tier_note} Suggested: ${preflight.recommended.vlm_model} + ${preflight.recommended.whisper_model}.`;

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
          const res = await callApi("install_tool", [name, allowSys]);
          showBanner(res.ok ? `Installing ${name} in background...` : (res.message || "Install skipped."), !res.ok);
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

    const box = byId("storage-drives");
    const dl = byId("non-system-drives");
    box.replaceChildren();
    dl.replaceChildren();

    const volumes = health.volumes || [];
    if (!volumes.length) {
      const emptyEl = document.createElement("p");
      emptyEl.className = "empty-state";
      emptyEl.textContent = "No storage volumes detected.";
      box.appendChild(emptyEl);
      return;
    }

    volumes.forEach((vol) => {
      const row = document.createElement("div");
      row.className = "drive-row";
      const head = document.createElement("div");
      head.className = "drive-row-head";
      const title = document.createElement("strong");
      title.textContent = `${vol.drive} ${vol.label ? "(" + vol.label + ")" : ""}`;
      const pill = document.createElement("span");
      pill.className = vol.is_system ? "pill pill-warn" : "pill pill-safe";
      pill.textContent = vol.is_system ? `OS Protected · ${vol.filesystem}` : vol.filesystem;
      head.appendChild(title);
      head.appendChild(pill);

      const cap = document.createElement("div");
      cap.className = "hint";
      cap.textContent = `${vol.free_gb} GB free of ${vol.total_gb} GB total`;
      row.appendChild(head);
      row.appendChild(cap);
      box.appendChild(row);

      if (!vol.is_system) {
        const opt = document.createElement("option");
        opt.value = vol.drive;
        dl.appendChild(opt);
      }
    });
  }

  function updateEndpoints(state) {
    const immichHealthy = Boolean(state.immich_healthy);
    byId("badge-immich").textContent = immichHealthy ? "Immich: Live" : "Immich: Stopped";
    byId("badge-immich").classList.toggle("pill-safe", immichHealthy);

    const localBtn = byId("autopilot.open_local");
    const tsBtn = byId("autopilot.open_tailscale");
    localBtn.href = IMMICH_LOCAL_URL;
    localBtn.classList.toggle("hidden", !immichHealthy);

    const ts = state.tailscale || {};
    if (ts.running && ts.dns_name) {
      const tsUrl = `https://${ts.dns_name}`;
      tsBtn.href = tsUrl;
      tsBtn.classList.remove("hidden");
      byId("autopilot-endpoint-text").textContent = `Private Tailscale HTTPS ready at ${tsUrl}`;
      byId("immich-status-text").textContent = `Immich ${immichHealthy ? `is live at ${IMMICH_LOCAL_URL}` : "compose ready"} and Tailnet HTTPS is ${tsUrl}.`;
    } else if (ts.state === "NeedsLogin" && ts.auth_url) {
      tsBtn.href = ts.auth_url;
      tsBtn.textContent = "Sign in to Tailscale";
      tsBtn.classList.remove("hidden");
      byId("autopilot-endpoint-text").textContent = "Tailscale requires sign-in before remote HTTPS is active.";
    } else {
      tsBtn.classList.add("hidden");
      byId("autopilot-endpoint-text").textContent = immichHealthy
        ? `Immich Web UI ready on ${IMMICH_LOCAL_URL}.`
        : "Start Autopilot or Immich to launch your private gallery.";
    }
  }

  function applyTelemetryAndLogs(state) {
    if (state.preflight) {
      renderTools(state.preflight);
    }
    updateEndpoints(state);
    const privacyPill = byId("badge-privacy");
    const localAi = state.ai_endpoint_local !== false;
    privacyPill.textContent = localAi ? "AI: on this machine" : "AI: remote Ollama host";
    privacyPill.classList.toggle("pill-safe", localAi);
    privacyPill.classList.toggle("pill-warn", !localAi);

    const tel = state.telemetry || {};
    const counts = tel.counts || {};
    const total = Number(counts.total || 0);
    const captioned = Number(counts.captioned || 0);
    byId("st-total").textContent = total;
    byId("st-dated").textContent = counts.dated || 0;
    byId("st-transcribed").textContent = counts.transcribed || 0;
    byId("st-captioned").textContent = captioned;
    byId("st-xmp").textContent = counts.xmp_written || 0;
    byId("st-stage").textContent = tel.stage || "idle";
    byId("supervisor-json").textContent = JSON.stringify(tel, null, 2);

    const pct = total > 0 ? Math.min(100, Math.round((captioned / total) * 100)) : (state.running ? 15 : 0);
    byId("autopilot-progress-fill").style.width = `${pct}%`;

    const isRunning = Boolean(state.running);
    byId("autopilot.start_btn").disabled = isRunning;
    byId("autopilot.sync_diffs_btn").disabled = isRunning;
    byId("pipeline.run_all").disabled = isRunning;
    byId("pipeline.run_diffs").disabled = isRunning;
    byId("recovery-banner").classList.toggle("hidden", !state.crash_recovery);

    if (state.bridge_url) {
      byId("supervisor.toggle_bridge").textContent = "Stop Airgap HTTP Bridge";
      byId("supervisor-bridge-info").textContent = `Active at ${state.bridge_url} (zero media/path endpoints).`;
    } else {
      byId("supervisor.toggle_bridge").textContent = "Start Airgap HTTP Bridge";
    }

    const byChan = state.logs_by_channel || {};
    appendScrollLog("autopilot-logs", byChan.autopilot);
    appendScrollLog("setup-logs", byChan.setup);
    appendScrollLog("pipeline-logs", byChan.pipeline);
    appendScrollLog("storage-logs", byChan.storage);

    const facets = state.facets || {};
    const yearSel = byId("search.year_filter");
    if (yearSel && Array.isArray(facets.years)) {
      const curVal = yearSel.value;
      const existing = new Set(Array.from(yearSel.options).map((o) => o.value));
      facets.years.forEach((yr) => {
        if (!existing.has(yr)) {
          const opt = document.createElement("option");
          opt.value = yr;
          opt.textContent = yr;
          yearSel.appendChild(opt);
        }
      });
      yearSel.value = curVal;
    }

    const lastRes = state.last_job_result || {};
    if (lastRes.channel === "storage" && !state.running && lastRes.method) {
      const msg = lastRes.ok ? `Backup mirror completed (${lastRes.method}).` : (lastRes.message || "Backup mirror failed.");
      showBanner(msg, !lastRes.ok);
    }
  }

  async function pollLogs() {
    const state = await callApi("get_state", []);
    applyTelemetryAndLogs(state);
  }

  async function refreshState() {
    const state = await callApi("get_state", []);
    const cfg = state.config || {};
    applyTheme(cfg.ui_theme || "system");
    setInputUnlessFocused("setup.source_mode", cfg.source_mode || "local");
    setInputUnlessFocused("autopilot.source_mode", cfg.source_mode || "local");
    setInputUnlessFocused("setup.rclone_remote", cfg.rclone_remote || "");
    setInputUnlessFocused("autopilot.rclone_remote", cfg.rclone_remote || "");
    setInputUnlessFocused("setup.archive_dir", cfg.archive_dir || "");
    setInputUnlessFocused("autopilot.archive_dir", cfg.archive_dir || "");
    setInputUnlessFocused("setup.work_dir", cfg.work_dir || "");
    setInputUnlessFocused("immich.compose_dir", cfg.immich_dir || "");
    setInputUnlessFocused("immich.access_mode", cfg.immich_access_mode || "tailscale");
    setInputUnlessFocused("autopilot.access_mode", cfg.immich_access_mode || "tailscale");
    setInputUnlessFocused("immich.domain", cfg.immich_domain || "");
    setInputUnlessFocused("immich.cloudflare_token", cfg.cloudflare_tunnel_token || "");
    byId("immich.cloudflare_token").placeholder = cfg.cloudflare_tunnel_token_set ? "Token saved. Type a new one to replace it." : "Paste tunnel token";
    setInputUnlessFocused("immich.api_url", cfg.immich_url || "");
    setInputUnlessFocused("immich.api_key", cfg.immich_api_key || "");
    byId("immich.api_key").placeholder = cfg.immich_api_key_set ? "API key saved. Type a new one to replace it." : "Paste Immich API key";
    byId("immich.write_captions").checked = Boolean(cfg.write_immich_captions);
    setInputUnlessFocused("storage.backup_dir", cfg.backup_dir || "");
    setInputUnlessFocused("autopilot.backup_dir", cfg.backup_dir || "");
    setInputUnlessFocused("setup.vlm_model", cfg.vlm_model || "qwen3-vl:4b");
    setInputUnlessFocused("setup.whisper_model", cfg.whisper_model || "large-v3-turbo");
    setInputUnlessFocused("setup.caption_language", cfg.caption_language || "en");
    byId("setup.enable_whisper").checked = cfg.enable_whisper !== false;
    byId("setup.write_exif").checked = Boolean(cfg.write_exif_dates);
    byId("setup.enable_lossless").checked = Boolean(cfg.enable_lossless_jpeg);
    byId("setup.merge_sidecars").checked = Boolean(cfg.merge_existing_sidecars);
    byId("autopilot.include_immich").checked = cfg.autopilot_include_immich !== false;
    byId("autopilot.include_backup").checked = Boolean(cfg.auto_mirror_backup);

    const mode = cfg.source_mode || "local";
    byId("rclone-remote-wrap").classList.toggle("hidden", mode !== "rclone");
    byId("autopilot-rclone-wrap").classList.toggle("hidden", mode !== "rclone");
    const accessMode = cfg.immich_access_mode || "tailscale";
    byId("immich-domain-wrap").classList.toggle("hidden", accessMode !== "caddy");
    byId("immich-cloudflare-wrap").classList.toggle("hidden", accessMode !== "cloudflare");

    applyTelemetryAndLogs(state);
    const prompts = state.prompts || {};
    setInputUnlessFocused("supervisor.prompt_system", prompts.system_prompt || "");
    setInputUnlessFocused("supervisor.prompt_user", prompts.user_prompt || "");
    if (state.config_warning) {
      showBanner(`Your settings file could not be read, so defaults are in use. A copy of the old file is at ${state.config_warning}. Delete that copy to hide this message.`, true);
    }
  }

  function gatherSettingsPayload(preferAutopilot) {
    const srcMode = preferAutopilot ? byId("autopilot.source_mode").value : byId("setup.source_mode").value;
    const remote = preferAutopilot ? byId("autopilot.rclone_remote").value.trim() : byId("setup.rclone_remote").value.trim();
    const archDir = preferAutopilot ? byId("autopilot.archive_dir").value.trim() : byId("setup.archive_dir").value.trim();
    const backDir = preferAutopilot ? byId("autopilot.backup_dir").value.trim() : byId("storage.backup_dir").value.trim();
    const accMode = preferAutopilot ? byId("autopilot.access_mode").value : byId("immich.access_mode").value;
    return {
      source_mode: srcMode,
      rclone_remote: remote,
      archive_dir: archDir,
      work_dir: byId("setup.work_dir").value.trim(),
      immich_dir: byId("immich.compose_dir").value.trim(),
      immich_access_mode: accMode,
      immich_domain: byId("immich.domain").value.trim(),
      cloudflare_tunnel_token: byId("immich.cloudflare_token").value.trim(),
      immich_url: byId("immich.api_url").value.trim(),
      immich_api_key: byId("immich.api_key").value.trim(),
      write_immich_captions: byId("immich.write_captions").checked,
      backup_dir: backDir,
      vlm_model: byId("setup.vlm_model").value.trim(),
      whisper_model: byId("setup.whisper_model").value.trim(),
      caption_language: byId("setup.caption_language").value,
      enable_whisper: byId("setup.enable_whisper").checked,
      write_exif_dates: byId("setup.write_exif").checked,
      enable_lossless_jpeg: byId("setup.enable_lossless").checked,
      merge_existing_sidecars: byId("setup.merge_sidecars").checked,
      autopilot_include_immich: byId("autopilot.include_immich").checked,
      auto_mirror_backup: byId("autopilot.include_backup").checked
    };
  }

  async function executeSearch() {
    const query = byId("search.query_input").value.trim();
    const year = byId("search.year_filter").value;
    const mtype = byId("search.type_filter").value;
    byId("search-summary").textContent = "Searching...";
    let res;
    try {
      res = await callApi("search_archive", [query, 50, year, mtype]);
    } catch (_err) {
      byId("search-summary").textContent = "Search failed. Check that VaultPilot is still running.";
      return;
    }
    const box = byId("search-results");
    box.replaceChildren();
    byId("search-summary").textContent = `Found ${res.count || 0} matching item(s) out of ${(res.facets && res.facets.indexed) || 0} indexed.`;
    if (!res.results || !res.results.length) {
      const emptyEl = document.createElement("p");
      emptyEl.className = "empty-state";
      const indexed = (res.facets && res.facets.indexed) || 0;
      emptyEl.textContent = indexed === 0 ? "Nothing is indexed yet. Run Autopilot or the Pipeline tab first." : `No results for "${query}". Try fewer words or clear the filters.`;
      box.appendChild(emptyEl);
      return;
    }
    res.results.forEach((item) => {
      const panelCard = document.createElement("div");
      panelCard.className = "search-result-panel";
      const thumb = document.createElement(item.media_type === "image" ? "img" : "div");
      thumb.className = "result-thumb";
      if (item.media_type === "image") {
        thumb.alt = "";
        thumb.loading = "lazy";
        const tokenEl = document.querySelector('meta[name="vaultpilot-token"]');
        const apiToken = tokenEl ? String(tokenEl.getAttribute("content") || "") : "";
        const tokenParam = apiToken ? `&token=${encodeURIComponent(apiToken)}` : "";
        thumb.src = `/thumb?rel=${encodeURIComponent(item.rel_path || "")}${tokenParam}`;
        thumb.addEventListener("error", () => { thumb.style.visibility = "hidden"; });
      } else {
        thumb.classList.add("result-thumb-empty");
        thumb.textContent = "Video";
      }
      const textCol = document.createElement("div");
      const head = document.createElement("div");
      head.className = "result-head";
      const title = document.createElement("strong");
      title.textContent = item.rel_path || "";
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "btn btn-secondary btn-compact";
      openBtn.textContent = "Open Folder";
      openBtn.addEventListener("click", async () => {
        const openRes = await callApi("open_media_location", [item.rel_path || ""]);
        if (!openRes.ok) {
          showBanner(openRes.message || "Could not open folder.", true);
        }
      });
      head.appendChild(title);
      head.appendChild(openBtn);

      const meta = document.createElement("div");
      meta.className = "hint";
      const dateStr = [item.year, item.month, item.day].filter(Boolean).join("-") || "unknown date";
      meta.textContent = `${dateStr} | ${item.media_type || "media"} | People: ${item.people || "none"}`;
      const body = document.createElement("div");
      body.textContent = item.summary || "";
      textCol.appendChild(head);
      textCol.appendChild(meta);
      textCol.appendChild(body);
      if (item.ocr_text) {
        const ocr = document.createElement("div");
        ocr.className = "hint";
        ocr.textContent = `OCR: ${item.ocr_text}`;
        textCol.appendChild(ocr);
      }
      if (item.transcript_snippet) {
        const tr = document.createElement("div");
        tr.className = "hint";
        tr.textContent = `Speech: ${item.transcript_snippet}`;
        textCol.appendChild(tr);
      }
      if (item.tags) {
        const tagRow = document.createElement("div");
        tagRow.className = "tag-row";
        String(item.tags).split(",").slice(0, 8).forEach((t) => {
          const clean = t.trim();
          if (!clean) {
            return;
          }
          const chip = document.createElement("span");
          chip.className = "tag-chip";
          chip.textContent = clean;
          tagRow.appendChild(chip);
        });
        textCol.appendChild(tagRow);
      }
      panelCard.appendChild(thumb);
      panelCard.appendChild(textCol);
      box.appendChild(panelCard);
    });
  }

  function wireEvents() {
    byId("theme.toggle").addEventListener("click", async () => {
      const next = THEME_ORDER[(THEME_ORDER.indexOf(themeMode) + 1) % THEME_ORDER.length];
      applyTheme(next);
      await callApi("save_settings", [{ ui_theme: next }]);
    });

    const tabButtons = Array.from(document.querySelectorAll(".tab-btn"));
    tabButtons.forEach((btn, idx) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
      btn.addEventListener("keydown", (ev) => {
        let nextIdx = -1;
        if (ev.key === "ArrowRight") {
          nextIdx = (idx + 1) % tabButtons.length;
        } else if (ev.key === "ArrowLeft") {
          nextIdx = (idx - 1 + tabButtons.length) % tabButtons.length;
        } else if (ev.key === "Home") {
          nextIdx = 0;
        } else if (ev.key === "End") {
          nextIdx = tabButtons.length - 1;
        }
        if (nextIdx >= 0) {
          ev.preventDefault();
          const targetBtn = tabButtons[nextIdx];
          switchTab(targetBtn.dataset.tab);
          targetBtn.focus();
        }
      });
    });

    byId("autopilot.source_mode").addEventListener("change", (ev) => {
      byId("setup.source_mode").value = ev.target.value;
      byId("autopilot-rclone-wrap").classList.toggle("hidden", ev.target.value !== "rclone");
      byId("rclone-remote-wrap").classList.toggle("hidden", ev.target.value !== "rclone");
    });
    byId("setup.source_mode").addEventListener("change", (ev) => {
      byId("autopilot.source_mode").value = ev.target.value;
      byId("rclone-remote-wrap").classList.toggle("hidden", ev.target.value !== "rclone");
      byId("autopilot-rclone-wrap").classList.toggle("hidden", ev.target.value !== "rclone");
    });
    byId("autopilot.rclone_remote").addEventListener("input", (ev) => {
      byId("setup.rclone_remote").value = ev.target.value;
    });
    byId("autopilot.archive_dir").addEventListener("input", (ev) => {
      byId("setup.archive_dir").value = ev.target.value;
    });
    byId("autopilot.backup_dir").addEventListener("input", (ev) => {
      byId("storage.backup_dir").value = ev.target.value;
    });
    byId("autopilot.access_mode").addEventListener("change", (ev) => {
      byId("immich.access_mode").value = ev.target.value;
      byId("immich-domain-wrap").classList.toggle("hidden", ev.target.value !== "caddy");
      byId("immich-cloudflare-wrap").classList.toggle("hidden", ev.target.value !== "cloudflare");
    });
    byId("immich.access_mode").addEventListener("change", (ev) => {
      byId("autopilot.access_mode").value = ev.target.value;
      byId("immich-domain-wrap").classList.toggle("hidden", ev.target.value !== "caddy");
      byId("immich-cloudflare-wrap").classList.toggle("hidden", ev.target.value !== "cloudflare");
    });

    byId("autopilot.browse_archive").addEventListener("click", () => pickFolderInto("autopilot.archive_dir", "setup.archive_dir"));
    byId("autopilot.browse_backup").addEventListener("click", () => pickFolderInto("autopilot.backup_dir", "storage.backup_dir"));
    byId("setup.browse_archive").addEventListener("click", () => pickFolderInto("setup.archive_dir", "autopilot.archive_dir"));
    byId("setup.browse_work").addEventListener("click", () => pickFolderInto("setup.work_dir"));
    byId("immich.browse_compose").addEventListener("click", () => pickFolderInto("immich.compose_dir"));
    byId("storage.browse_backup").addEventListener("click", () => pickFolderInto("storage.backup_dir", "autopilot.backup_dir"));

    byId("autopilot.start_btn").addEventListener("click", async () => {
      const payload = gatherSettingsPayload(true);
      const allowSys = byId("autopilot.confirm_system").checked || byId("setup.confirm_system").checked;
      const res = await callApi("start_autopilot", [
        payload,
        allowSys,
        byId("autopilot.include_immich").checked,
        byId("autopilot.include_backup").checked,
        true
      ]);
      showBanner(res.ok ? "Complete 1-Click Autopilot started." : (res.message || "Could not start Autopilot."), !res.ok);
    });
    byId("autopilot.sync_diffs_btn").addEventListener("click", async () => {
      await callApi("save_settings", [gatherSettingsPayload(true)]);
      const res = await callApi("start_diff_sync", [
        "autopilot",
        byId("autopilot.include_backup").checked,
        true
      ]);
      showBanner(res.ok ? "Incremental diff sync started (new, renamed, metadata, and face updates)." : (res.message || "Could not start diff sync."), !res.ok);
    });
    byId("autopilot.dry_run_btn").addEventListener("click", async () => {
      const res = await callApi("preview_dry_run", [gatherSettingsPayload(true), "autopilot"]);
      if (res.ok) {
        const est = res.estimated_by_stage || {};
        byId("autopilot-logs").textContent = [
          "Dry Run Plan (no files modified):",
          `Files To Scan: ${res.files_to_scan || 0} | Audit/Dates/VLM Needed: ${est.vlm || 0}`,
          `Sidecars To Create: ${res.sidecars_to_create || 0} | Merge: ${res.sidecars_to_merge || 0} | Foreign Kept: ${res.sidecars_skipped_foreign || 0}`
        ].join("\n");
        showBanner(`Dry run: ${res.files_to_scan || 0} media files (${est.vlm || 0} needing VLM).`, false);
      } else {
        showBanner(res.message || "Dry run failed.", true);
      }
    });
    byId("autopilot.pause_btn").addEventListener("click", async () => {
      await callApi("control_pipeline", ["pause"]);
      showBanner("Pause requested.", false);
    });
    byId("autopilot.resume_btn").addEventListener("click", async () => {
      await callApi("control_pipeline", ["resume"]);
      showBanner("Resumed.", false);
    });
    byId("autopilot.stop_btn").addEventListener("click", async () => {
      await callApi("control_pipeline", ["stop"]);
      showBanner("Stop requested cleanly at checkpoint.", false);
    });
    byId("autopilot.resume_recovery").addEventListener("click", async () => {
      const res = await callApi("start_pipeline", [null, null]);
      showBanner(res.ok ? "Resuming interrupted run from checkpoint." : (res.message || "Could not resume."), !res.ok);
    });
    byId("autopilot.reset_idle").addEventListener("click", async () => {
      if (!window.confirm("Reset pipeline state to idle?")) {
        return;
      }
      await callApi("control_pipeline", ["reset_idle"]);
      showBanner("Pipeline state reset to idle.", false);
      await pollLogs();
    });

    async function withConfigLock(actionFn) {
      const btns = [byId("setup.save_config"), byId("setup.apply_recommended")];
      btns.forEach((btn) => { if (btn) { btn.disabled = true; } });
      try {
        await actionFn();
      } finally {
        btns.forEach((btn) => { if (btn) { btn.disabled = false; } });
      }
    }

    byId("setup.save_config").addEventListener("click", () => withConfigLock(async () => {
      const res = await callApi("save_settings", [gatherSettingsPayload(false)]);
      showBanner(res.ok ? "Settings saved." : (res.message || "Failed to save settings."), !res.ok);
      await refreshState();
    }));
    byId("setup.apply_recommended").addEventListener("click", () => withConfigLock(async () => {
      const res = await callApi("apply_hardware_defaults", []);
      showBanner(res.ok ? `Applied GPU recommendations: ${res.config.vlm_model} + ${res.config.whisper_model}.` : "Failed to apply.", !res.ok);
      await refreshState();
    }));
    byId("setup.refresh_preflight").addEventListener("click", refreshState);
    byId("setup.auto_setup").addEventListener("click", async () => {
      await callApi("save_settings", [gatherSettingsPayload(false)]);
      const allowSys = byId("setup.confirm_system").checked;
      const res = await callApi("start_auto_setup", [allowSys]);
      showBanner(res.ok ? "Auto-setup and model pull started." : (res.message || "Could not start setup."), !res.ok);
    });

    byId("pipeline.run_all").addEventListener("click", async () => {
      await callApi("save_settings", [gatherSettingsPayload(false)]);
      const res = await callApi("start_pipeline", [null, null]);
      showBanner(res.ok ? "Pipeline started." : (res.message || "Could not start."), !res.ok);
    });
    byId("pipeline.run_diffs").addEventListener("click", async () => {
      await callApi("save_settings", [gatherSettingsPayload(false)]);
      const res = await callApi("start_diff_sync", ["pipeline", false, true]);
      showBanner(res.ok ? "Diff sync started (new, renamed, metadata, and face updates)." : (res.message || "Could not start diff sync."), !res.ok);
    });
    byId("pipeline.dry_run_btn").addEventListener("click", async () => {
      const res = await callApi("preview_dry_run", [gatherSettingsPayload(false), "pipeline"]);
      if (res.ok) {
        const est = res.estimated_by_stage || {};
        byId("pipeline-logs").textContent = [
          "Dry Run Plan (no files modified):",
          `Files To Scan: ${res.files_to_scan || 0} | Audit/Dates/VLM Needed: ${est.vlm || 0}`,
          `Sidecars To Create: ${res.sidecars_to_create || 0} | Merge: ${res.sidecars_to_merge || 0} | Foreign Kept: ${res.sidecars_skipped_foreign || 0}`
        ].join("\n");
        showBanner(`Dry run: ${res.files_to_scan || 0} media files.`, false);
      } else {
        showBanner(res.message || "Dry run failed.", true);
      }
    });
    byId("pipeline.undo_sidecars").addEventListener("click", async () => {
      if (!window.confirm("Remove VaultPilot XMP sidecars? Foreign XMP files stay untouched.")) {
        return;
      }
      const res = await callApi("remove_sidecars", [false]);
      if (res.ok) {
        const removedTotal = (res.xmp_removed || 0) + (res.srt_removed || 0);
        byId("pipeline-logs").textContent = `Removed ${res.xmp_removed || 0} .xmp and ${res.srt_removed || 0} .srt file(s); kept ${res.foreign_skipped || 0} foreign sidecar(s).`;
        showBanner(`Removed ${removedTotal} VaultPilot sidecar(s).`, false);
        await pollLogs();
      } else {
        showBanner(res.message || "Sidecar removal failed.", true);
      }
    });
    byId("pipeline.pause").addEventListener("click", async () => {
      await callApi("control_pipeline", ["pause"]);
      showBanner("Pipeline pause requested.", false);
    });
    byId("pipeline.resume").addEventListener("click", async () => {
      await callApi("control_pipeline", ["resume"]);
      showBanner("Pipeline resumed.", false);
    });
    byId("pipeline.retry_errors").addEventListener("click", async () => {
      const res = await callApi("control_pipeline", ["retry_errors"]);
      const cleared = (res.control && res.control.cleared_errors) || 0;
      showBanner(`Cleared ${cleared} retryable error(s). Click Run Full Pipeline to re-process.`, false);
    });
    byId("pipeline.stop").addEventListener("click", async () => {
      await callApi("control_pipeline", ["stop"]);
      showBanner("Pipeline stop requested.", false);
    });

    byId("immich.generate_compose").addEventListener("click", async () => {
      await callApi("save_settings", [gatherSettingsPayload(false)]);
      const res = await callApi("setup_immich", [false]);
      byId("immich-status-text").textContent = res.ok
        ? `Generated ${res.files.compose_file} (${res.files.mount}, mode: ${res.files.access_mode}).`
        : (res.message || "Failed.");
      showBanner(res.ok ? "Immich compose generated." : res.message, !res.ok);
    });
    byId("immich.start_stack").addEventListener("click", async () => {
      await callApi("save_settings", [gatherSettingsPayload(false)]);
      const res = await callApi("setup_immich", [true]);
      showBanner(res.ok ? "Starting Immich containers in background..." : (res.message || "Immich start failed."), !res.ok);
    });
    byId("immich.tailscale_serve").addEventListener("click", async () => {
      const res = await callApi("enable_tailscale", []);
      byId("immich-status-text").textContent = res.ok
        ? `Tailscale HTTPS active at ${res.tailnet_url}`
        : (res.message || "Tailscale publish pending.");
      showBanner(res.ok ? `Published on Tailnet: ${res.tailnet_url}` : (res.message || "Tailscale publish pending."), !res.ok);
    });

    byId("storage.refresh_drives").addEventListener("click", async () => {
      const res = await callApi("inspect_storage", [byId("setup.archive_dir").value.trim()]);
      renderStorage(res);
      showBanner(`Inspected ${res.filesystem || "storage"} (${res.free_gb || 0} GB free).`, false);
    });
    byId("storage.mirror_btn").addEventListener("click", async () => {
      const backupDir = byId("storage.backup_dir").value.trim();
      const verify = byId("storage.verify_mirror").checked;
      await callApi("save_settings", [{ backup_dir: backupDir }]);
      const res = await callApi("mirror_backup", [backupDir, verify]);
      showBanner(res.ok ? "Backup mirror started in background..." : (res.message || "Mirror failed."), !res.ok);
    });
    byId("storage.verify_btn").addEventListener("click", async () => {
      const backupDir = byId("storage.backup_dir").value.trim();
      const res = await callApi("verify_backup", [backupDir, false]);
      showBanner(res.ok ? "Backup SHA-256 verification started in background..." : (res.message || "Verification failed."), !res.ok);
      await pollLogs();
    });
    byId("storage.format_preview").addEventListener("click", async () => {
      const drive = byId("storage.format_drive").value.trim();
      const fs = byId("storage.format_fs").value;
      const label = byId("storage.format_label").value.trim();
      const res = await callApi("format_drive", [drive, fs, label, "", false]);
      if (res.ok && res.confirm_token) {
        byId("storage-logs").textContent = ["Format Preview:", `Command: ${res.cmd.join(" ")}`, `Required Confirm Token: ${res.confirm_token}`].join("\n");
        showBanner(`Preview ready. Type '${res.confirm_token}' and check confirm to format.`, false);
      } else {
        showBanner(res.message || "Format blocked.", true);
      }
    });
    byId("storage.format_execute").addEventListener("click", async () => {
      const drive = byId("storage.format_drive").value.trim();
      const fs = byId("storage.format_fs").value;
      const label = byId("storage.format_label").value.trim();
      const token = byId("storage.format_token").value.trim();
      if (!byId("storage.format_confirm").checked || !token) {
        showBanner("Preview first, check confirm box, and enter the exact confirmation token.", true);
        return;
      }
      const res = await callApi("format_drive", [drive, fs, label, token, true]);
      byId("storage-logs").textContent = JSON.stringify(res, null, 2);
      showBanner(res.ok ? "Volume formatted cleanly." : (res.message || "Format failed."), !res.ok);
    });

    byId("search.submit_btn").addEventListener("click", executeSearch);
    byId("search.query_input").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        executeSearch();
      }
    });
    byId("search.year_filter").addEventListener("change", executeSearch);
    byId("search.type_filter").addEventListener("change", executeSearch);

    byId("supervisor.save_prompts").addEventListener("click", async () => {
      const res = await callApi("save_prompt_templates", [
        byId("supervisor.prompt_system").value,
        byId("supervisor.prompt_user").value,
        "1"
      ]);
      showBanner(res.ok ? "Prompts validated and saved." : (res.message || "Prompt save failed."), !res.ok);
    });
    byId("supervisor.reset_prompts").addEventListener("click", async () => {
      if (!window.confirm("Restore prompt templates to defaults?")) {
        return;
      }
      const res = await callApi("reset_prompt_templates", []);
      if (res.ok) {
        byId("supervisor.prompt_system").value = res.system_prompt || "";
        byId("supervisor.prompt_user").value = res.user_prompt || "";
        showBanner("Prompt templates restored to defaults.", false);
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
    if (tabs.length < 6) {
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
      if (
        byId("tab-autopilot").classList.contains("active") ||
        byId("tab-setup").classList.contains("active") ||
        byId("tab-pipeline").classList.contains("active") ||
        byId("tab-immich").classList.contains("active") ||
        byId("tab-supervisor").classList.contains("active")
      ) {
        pollLogs().catch(() => {});
      }
    }, 2000);
  });
})();
