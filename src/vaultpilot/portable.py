"""Self-contained portable drive packager and standalone offline HTML library viewer."""
from dataclasses import asdict
import json
from pathlib import Path
import shutil
import sys
from typing import Any

from vaultpilot.config import AppConfig, save_config
from vaultpilot.db import ArchiveDatabase
from vaultpilot.gui.theme import VIEWER_THEME_CSS

_LAUNCHER_BAT = """@echo off
setlocal
set "DRIVE_ROOT=%~dp0"
if "%DRIVE_ROOT:~-1%"=="\\" set "DRIVE_ROOT=%DRIVE_ROOT:~0,-1%"
set "PORTABLE_CFG=%DRIVE_ROOT%\\.vaultpilot\\config.yaml"
if exist "%DRIVE_ROOT%\\.vaultpilot\\bin\\VaultPilot.exe" (
  start "" "%DRIVE_ROOT%\\.vaultpilot\\bin\\VaultPilot.exe" --config "%PORTABLE_CFG%"
  exit /b 0
)
where vaultpilot >nul 2>nul
if %ERRORLEVEL%==0 (
  start "" vaultpilot --config "%PORTABLE_CFG%"
  exit /b 0
)
if exist "%DRIVE_ROOT%\\VaultPilot_Library.html" (
  start "" "%DRIVE_ROOT%\\VaultPilot_Library.html"
  exit /b 0
)
echo Install VaultPilot desktop app or copy portable binaries into .vaultpilot\\bin\\VaultPilot.exe.
pause
"""

_LAUNCHER_SH = """#!/usr/bin/env sh
set -eu
DRIVE_ROOT="$(cd "$(dirname "$0")" && pwd)"
PORTABLE_CFG="$DRIVE_ROOT/.vaultpilot/config.yaml"
if [ -x "$DRIVE_ROOT/.vaultpilot/bin/VaultPilot" ]; then
  exec "$DRIVE_ROOT/.vaultpilot/bin/VaultPilot" --config "$PORTABLE_CFG"
fi
if command -v vaultpilot >/dev/null 2>&1; then
  exec vaultpilot --config "$PORTABLE_CFG"
fi
if [ -f "$DRIVE_ROOT/VaultPilot_Library.html" ]; then
  for opener in open xdg-open; do  # noqa: 32
    if command -v "$opener" >/dev/null 2>&1; then
      exec "$opener" "$DRIVE_ROOT/VaultPilot_Library.html"
    fi
  done
fi
echo "Open VaultPilot desktop app with --config $PORTABLE_CFG or open VaultPilot_Library.html in a browser."
"""

_VIEWER_STYLE = VIEWER_THEME_CSS + """
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }
.wrap { max-width: 1280px; margin: 0 auto; padding: 16px; }
.top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; }
.controls { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.ctl { min-height: 44px; padding: 8px 12px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 14px; }
.btn { min-height: 44px; padding: 8px 14px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface2); color: var(--text); font-weight: 600; cursor: pointer; }
.btn-p { background: var(--accent); border-color: var(--accent); color: var(--accentText); }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.chip { min-height: 36px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface2); color: var(--text); cursor: pointer; font-size: 13px; }
.chip.on { border-color: var(--accent); background: var(--accent); color: var(--accentText); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
.item { border: 1px solid var(--border); border-radius: 10px; background: var(--surface); overflow: hidden; display: flex; flex-direction: column; }
.thumb { width: 100%; aspect-ratio: 16/10; object-fit: cover; background: var(--surface2); display: block; }
.ibody { padding: 10px; display: flex; flex-direction: column; gap: 6px; flex: 1; }
.muted { color: var(--muted); font-size: 13px; }
.modal { position: fixed; inset: 0; background: var(--scrim); display: none; align-items: center; justify-content: center; padding: 16px; z-index: 50; }
.modal.open { display: flex; }
.dialog { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; max-width: 1120px; width: 100%; max-height: 92vh; overflow: auto; padding: 16px; display: grid; grid-template-columns: 1.4fr 1fr; gap: 16px; }
.media-box img, .media-box video { width: 100%; max-height: 68vh; border-radius: 8px; background: var(--bg); }
.cues { max-height: 280px; overflow: auto; border: 1px solid var(--border); border-radius: 8px; padding: 6px; display: flex; flex-direction: column; gap: 4px; background: var(--surface2); }
.cue { width: 100%; text-align: left; border: 1px solid transparent; background: transparent; color: var(--text); padding: 8px; border-radius: 6px; cursor: pointer; font-size: 13px; }
.cue.now { border-color: var(--accent); background: var(--surface); font-weight: 600; }
.meta-row { font-size: 13px; margin: 4px 0; }
@media (max-width: 860px) { .dialog { grid-template-columns: 1fr; } }
"""

_VIEWER_SCRIPT = """
const ITEMS = JSON.parse(document.getElementById('vp-catalog-data').textContent);
let activeTag = '';
let activePerson = '';
let blobUrl = '';
const qEl = document.getElementById('q');
const yEl = document.getElementById('yr');
const tEl = document.getElementById('tp');
const pEl = document.getElementById('pp');
const chipsEl = document.getElementById('chips');
const gridEl = document.getElementById('grid');
const countEl = document.getElementById('cnt');
const modalEl = document.getElementById('modal');
const mediaEl = document.getElementById('m-stage');
const metaEl = document.getElementById('m-meta');

function fmtTime(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return String(m).padStart(2, '0') + ':' + String(r).padStart(2, '0');
}
function fmtVtt(sec) {
  const ms = Math.max(0, Math.round((sec || 0) * 1000));
  const h = String(Math.floor(ms / 3600000)).padStart(2, '0');
  const m = String(Math.floor((ms % 3600000) / 60000)).padStart(2, '0');
  const s = String(Math.floor((ms % 60000) / 1000)).padStart(2, '0');
  const f = String(ms % 1000).padStart(3, '0');
  return h + ':' + m + ':' + s + '.' + f;
}
function buildFacets() {
  const years = new Set(), people = new Set(), tags = new Map();
  ITEMS.forEach((it) => {
    if (it.date_iso && it.date_iso.length >= 4) years.add(it.date_iso.slice(0, 4));
    (it.people || []).forEach((p) => { if (p) people.add(p); });
    ((it.vlm && it.vlm.tags) || []).forEach((tg) => { tags.set(tg, (tags.get(tg) || 0) + 1); });
  });
  Array.from(years).sort().reverse().forEach((y) => {
    const o = document.createElement('option'); o.value = y; o.textContent = y; yEl.appendChild(o);
  });
  Array.from(people).sort().forEach((p) => {
    const o = document.createElement('option'); o.value = p; o.textContent = p; pEl.appendChild(o);
  });
  Array.from(tags.entries()).sort((a, b) => b[1] - a[1]).slice(0, 24).forEach(([tg]) => {
    const b = document.createElement('button');
    b.className = 'chip';
    b.textContent = tg;
    b.onclick = () => { activeTag = activeTag === tg ? '' : tg; draw(); };
    chipsEl.appendChild(b);
  });
}
function esc(val) {
  return String(val || '').replace(/[&<>"]/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch]));
}
function renderList() {
  const q = qEl.value.trim().toLowerCase();
  const yr = yEl.value;
  const tp = tEl.value;
  const pp = pEl.value || activePerson;
  Array.from(chipsEl.children).forEach((el) => el.classList.toggle('on', el.textContent === activeTag));
  const out = ITEMS.filter((it) => {
    if (yr && !String(it.date_iso || '').startsWith(yr)) return false;
    if (tp && it.media_type !== tp) return false;
    if (pp && !(it.people || []).includes(pp)) return false;
    if (activeTag && !((it.vlm && it.vlm.tags) || []).includes(activeTag)) return false;
    if (!q) return true;
    const v = it.vlm || {};
    const hay = [it.rel_path, it.date_iso, (it.people || []).join(' '), v.summary, v.detailed_description, (v.tags || []).join(' '), (v.ocr_text || []).join(' '), it.transcript_text].join(' ').toLowerCase();
    return q.split(/\\s+/).every((tok) => hay.includes(tok));
  });
  countEl.textContent = out.length + ' of ' + ITEMS.length + ' items';
  gridEl.innerHTML = '';
  out.slice(0, 240).forEach((it) => {
    const card = document.createElement('article');
    card.className = 'item';
    const mediaTag = it.media_type === 'video'
      ? '<video class="thumb" preload="metadata" muted src="' + encodeURI(it.rel_path) + '"></video>'
      : '<img class="thumb" loading="lazy" alt="" src="' + encodeURI(it.rel_path) + '">';
    const sum = (it.vlm && it.vlm.summary) || '';
    const people = (it.people || []).join(', ');
    card.innerHTML = mediaTag + '<div class="ibody"><strong>' + esc(it.rel_path) + '</strong><div class="muted">' + esc(it.date_iso || 'unknown date') + (people ? ' | People: ' + esc(people) : '') + '</div><div>' + esc(sum) + '</div><button class="btn btn-p" type="button">Open &amp; Inspect</button></div>';
    card.querySelector('button').onclick = () => openItem(it);
    gridEl.appendChild(card);
  });
}
function openItem(it) {
  if (blobUrl) { URL.revokeObjectURL(blobUrl); blobUrl = ''; }
  mediaEl.innerHTML = '';
  const segs = it.transcript_segments || [];
  if (it.media_type === 'video') {
    const vid = document.createElement('video');
    vid.controls = true;
    vid.src = encodeURI(it.rel_path);
    if (segs.length > 0) {
      const vtt = 'WEBVTT\\n\\n' + segs.map((s) => fmtVtt(s.start) + ' --> ' + fmtVtt(s.end) + '\\n' + s.text + '\\n').join('\\n');
      blobUrl = URL.createObjectURL(new Blob([vtt], { type: 'text/vtt' }));
      const tr = document.createElement('track');
      tr.kind = 'captions'; tr.label = 'Transcript'; tr.srclang = 'en'; tr.default = true; tr.src = blobUrl;
      vid.appendChild(tr);
    }
    mediaEl.appendChild(vid);
    vid.ontimeupdate = () => {
      const t = vid.currentTime;
      metaEl.querySelectorAll('.cue').forEach((btn) => {
        const s = Number(btn.dataset.start), e = Number(btn.dataset.end);
        btn.classList.toggle('now', t >= s && t <= e);
      });
    };
  } else {
    const img = document.createElement('img');
    img.src = encodeURI(it.rel_path);
    img.alt = it.rel_path;
    mediaEl.appendChild(img);
  }
  const v = it.vlm || {};
  const m = it.media_meta || {};
  const dims = m.width && m.height ? m.width + 'x' + m.height : '';
  const cuesHtml = segs.length > 0
    ? segs.map((s) => '<button type="button" class="cue" data-start="' + s.start + '" data-end="' + s.end + '"><strong>[' + fmtTime(s.start) + ']</strong> ' + esc(s.text) + '</button>').join('')
    : '<div class="muted">' + esc(it.transcript_text || 'No spoken transcript stored.') + '</div>';
  metaEl.innerHTML = '<h2>' + esc(it.rel_path) + '</h2>'
    + '<div class="meta-row"><strong>Date:</strong> ' + esc(it.date_iso || 'unknown') + ' (' + esc(it.date_source || 'unknown') + ')</div>'
    + '<div class="meta-row"><strong>People:</strong> ' + esc((it.people || []).join(', ') || 'none') + '</div>'
    + '<div class="meta-row"><strong>Tags:</strong> ' + esc((v.tags || []).join(', ') || 'none') + '</div>'
    + '<div class="meta-row"><strong>Summary:</strong> ' + esc(v.summary || '') + '</div>'
    + '<div class="meta-row"><strong>Description:</strong> ' + esc(v.detailed_description || '') + '</div>'
    + (v.ocr_text && v.ocr_text.length ? '<div class="meta-row"><strong>OCR:</strong> ' + esc(v.ocr_text.join('; ')) + '</div>' : '')
    + '<div class="meta-row"><strong>Technical:</strong> ' + esc([dims, m.codec || '', m.camera_model || '', it.dup_group ? 'dup:' + it.dup_group : ''].filter(Boolean).join(' | ') || 'standard media') + '</div>'
    + '<div class="meta-row"><strong>Transcript Cues</strong></div>'
    + '<div class="cues">' + cuesHtml + '</div>'
    + '<div style="margin-top:10px"><button id="m-close" class="btn" type="button">Close</button></div>';
  metaEl.querySelectorAll('.cue').forEach((btn) => {
    btn.onclick = () => {
      const vid = mediaEl.querySelector('video');
      if (vid) { vid.currentTime = Number(btn.dataset.start || 0); vid.play().catch(() => {}); }
    };
  });
  document.getElementById('m-close').onclick = () => {
    const vid = mediaEl.querySelector('video'); if (vid) vid.pause();
    modalEl.classList.remove('open');
  };
  modalEl.classList.add('open');
}
function draw() { renderList(); }
document.getElementById('th').onclick = () => {
  const cur = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = cur;
};
[qEl, yEl, tEl, pEl].forEach((el) => el.addEventListener('input', draw));
buildFacets();
draw();
"""


def build_offline_viewer_html(items: list[dict[str, Any]], title: str = "VaultPilot Portable Library") -> str:
    # Build a standalone XSS-safe offline HTML media/transcript viewer bundled beside archive files.
    encoded = json.dumps(items, ensure_ascii=False).replace("</", "<\\/")
    return (
        "<!doctype html>\n"
        '<html lang="en" data-theme="dark">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        f"  <title>{title}</title>\n"
        f"  <style>{_VIEWER_STYLE}</style>\n"
        "</head>\n"
        "<body>\n"
        '  <div class="wrap">\n'
        '    <div class="top">\n'
        f"      <div><h1>{title}</h1><div id=\"cnt\" class=\"muted\"></div></div>\n"
        '      <button id="th" class="btn" type="button">Switch Theme</button>\n'
        "    </div>\n"
        '    <div class="controls">\n'
        '      <input id="q" class="ctl" type="search" placeholder="Search captions, speech, people, tags, OCR..." style="flex:1 1 260px" />\n'
        '      <select id="yr" class="ctl"><option value="">All Years</option></select>\n'
        '      <select id="tp" class="ctl"><option value="">Photos + Videos</option><option value="image">Photos</option><option value="video">Videos</option></select>\n'
        '      <select id="pp" class="ctl"><option value="">All People</option></select>\n'
        "    </div>\n"
        '    <div id="chips" class="chips"></div>\n'
        '    <div id="grid" class="grid"></div>\n'
        "  </div>\n"
        '  <div id="modal" class="modal" role="dialog" aria-modal="true">\n'
        '    <div class="dialog">\n'
        '      <div id="m-stage" class="media-box"></div>\n'
        '      <div id="m-meta"></div>\n'
        "    </div>\n"
        "  </div>\n"
        f'  <script id="vp-catalog-data" type="application/json">{encoded}</script>\n'
        f"  <script>{_VIEWER_SCRIPT}</script>\n"
        "</body>\n"
        "</html>\n"
    )


def _copy_running_app_binaries(bin_dir: Path) -> bool:
    # Copy frozen desktop binary folder onto the external drive when running a packaged build.
    exe_path = Path(sys.executable).resolve()
    bin_dir.mkdir(parents=True, exist_ok=True)
    if getattr(sys, "frozen", False):
        src_dir = exe_path.parent
        shutil.copytree(src_dir, bin_dir, dirs_exist_ok=True)
        return True
    if exe_path.name.lower().startswith("vaultpilot") and exe_path.is_file():
        shutil.copy2(exe_path, bin_dir / exe_path.name)
        return True
    return False


def prepare_portable_drive_bundle(
    cfg: AppConfig,
    copy_app_binaries: bool = False,
    redacted: bool = False,
) -> dict[str, Any]:
    # Export portable config, self-contained library HTML viewer, and cross-platform drive launchers into archive_dir.
    if not cfg.archive_dir:
        raise ValueError("archive_dir is required before preparing portable drive bundle.")
    archive_dir = Path(cfg.archive_dir).resolve()
    if not archive_dir.is_dir():
        raise ValueError("Archive folder does not exist.")

    vault_dir = archive_dir / ".vaultpilot"
    vault_dir.mkdir(parents=True, exist_ok=True)
    work_dir = cfg.resolved_work_dir()
    db = ArchiveDatabase(work_dir)
    items = db.list_library_items_for_export()

    portable_cfg = AppConfig(**asdict(cfg))
    portable_cfg.archive_dir = "."
    portable_cfg.work_dir = ".vaultpilot/work"
    portable_cfg.portable_mode = True
    portable_cfg.immich_api_key = ""
    portable_cfg.cloudflare_tunnel_token = ""
    portable_cfg.immich_pg_dsn = ""
    cfg_file = save_config(portable_cfg, vault_dir / "config.yaml")

    viewer_file = archive_dir / "VaultPilot_Library.html"
    viewer_tmp = archive_dir / "VaultPilot_Library.html.tmp"
    viewer_tmp.write_text(build_offline_viewer_html(items), encoding="utf-8")
    viewer_tmp.replace(viewer_file)

    bat_file = archive_dir / "Launch_VaultPilot.bat"
    bat_file.write_text(_LAUNCHER_BAT, encoding="utf-8")

    sh_file = archive_dir / "Launch_VaultPilot.sh"
    sh_file.write_text(_LAUNCHER_SH, encoding="utf-8")
    if not sys.platform.startswith("win"):
        sh_file.chmod(0o755)

    copied_binaries = False
    if copy_app_binaries:
        copied_binaries = _copy_running_app_binaries(vault_dir / "bin")

    out: dict[str, Any] = {
        "ok": True,
        "indexed_items": len(items),
        "copied_app_binaries": copied_binaries,
        "viewer_ready": viewer_file.is_file(),
        "launchers_written": True,
    }
    if not redacted:
        out["viewer_html"] = str(viewer_file)
        out["portable_config"] = str(cfg_file)
    return out
