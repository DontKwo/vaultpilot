import React from "react";
import type { AppConfigState, PreflightReport, TailscaleStatus } from "../api/types";
import { RubberBandScroll, useConfirmPulse } from "../ui/MotionPrimitives";

export interface AutopilotTabProps {
  config: AppConfigState;
  preflight?: PreflightReport;
  tailscale?: TailscaleStatus;
  immichHealthy: boolean;
  running: boolean;
  progressPct: number;
  logs: string[];
  allowSystem: boolean;
  onAllowSystemChange: (checked: boolean) => void;
  onUpdateConfig: (patch: Partial<AppConfigState>) => void;
  onBrowseFolder: (field: "archive_dir" | "backup_dir") => void;
  onStartAutopilot: () => void;
  onSyncDiffs: () => void;
  onDryRun: () => void;
  onExportPortable: () => void;
  onControl: (action: "pause" | "resume" | "stop") => void;
}

/** Primary one-click Autopilot workflow and live progress monitor. */
export const AutopilotTab: React.FC<AutopilotTabProps> = ({
  config,
  preflight,
  tailscale,
  immichHealthy,
  running,
  progressPct,
  logs,
  allowSystem,
  onAllowSystemChange,
  onUpdateConfig,
  onBrowseFolder,
  onStartAutopilot,
  onSyncDiffs,
  onDryRun,
  onExportPortable,
  onControl,
}) => {
  const startPulse = useConfirmPulse();
  const immichLocalUrl = "http://localhost:2283";
  const tsUrl = tailscale?.running && tailscale.dns_name ? `https://${tailscale.dns_name}` : "";
  const needsTsLogin = tailscale?.state === "NeedsLogin" && Boolean(tailscale.auth_url);

  let endpointSummary = immichHealthy
    ? `Immich Web UI ready on ${immichLocalUrl}.`
    : "Start Autopilot or Immich to launch your private gallery.";
  if (tsUrl) {
    endpointSummary = `Private Tailscale HTTPS ready at ${tsUrl}`;
  } else if (needsTsLogin) {
    endpointSummary = "Tailscale requires sign-in before remote HTTPS is active.";
  }

  return (
    <div className="grid-2">
      <div className="surface-panel">
        <h2>Autopilot</h2>
        <p className="hint">
          VaultPilot reads your files and writes two kinds of new files next to them: .xmp (captions and tags) and .srt
          (speech). It does not change, move or delete photos or videos unless you tick an option in Setup that says so.
        </p>
        <p className="hint">
          Handles tool installation, AI model downloads, Immich read-only setup, Tailscale HTTPS, full local AI
          captioning, and verified backup copy in one flow.
        </p>

        <label className="field-label" htmlFor="autopilot.source_mode">
          Where are your photos &amp; videos?
        </label>
        <select
          id="autopilot.source_mode"
          data-testid="autopilot.source_mode"
          className="input"
          aria-label="Autopilot Source Mode"
          value={config.source_mode}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void =>
            onUpdateConfig({ source_mode: ev.target.value })
          }
        >
          <option value="local">Already on a local folder or external drive</option>
          <option value="rclone">Download from cloud via rclone onto external drive</option>
        </select>

        {config.source_mode === "rclone" && (
          <div id="autopilot-rclone-wrap">
            <label className="field-label" htmlFor="autopilot.rclone_remote">
              Cloud rclone Remote Path
            </label>
            <input
              id="autopilot.rclone_remote"
              data-testid="autopilot.rclone_remote"
              className="input"
              type="text"
              placeholder="remote:media-archive"
              aria-label="Autopilot rclone Remote Path"
              value={config.rclone_remote}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ rclone_remote: ev.target.value })
              }
            />
          </div>
        )}

        <label className="field-label" htmlFor="autopilot.archive_dir">
          Archive Folder
        </label>
        <div className="input-row">
          <input
            id="autopilot.archive_dir"
            data-testid="autopilot.archive_dir"
            className="input"
            type="text"
            placeholder="media-archive"
            aria-label="Autopilot Archive Folder"
            value={config.archive_dir}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
              onUpdateConfig({ archive_dir: ev.target.value })
            }
          />
          <button
            type="button"
            id="autopilot.browse_archive"
            data-testid="autopilot.browse_archive"
            className="btn btn-secondary btn-compact"
            onClick={(): void => onBrowseFolder("archive_dir")}
          >
            Browse...
          </button>
        </div>

        <label className="field-label" htmlFor="autopilot.backup_dir">
          Backup Drive Folder (Optional Mirror)
        </label>
        <div className="input-row">
          <input
            id="autopilot.backup_dir"
            data-testid="autopilot.backup_dir"
            className="input"
            type="text"
            placeholder="backup-archive"
            aria-label="Autopilot Backup Folder"
            value={config.backup_dir}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
              onUpdateConfig({ backup_dir: ev.target.value })
            }
          />
          <button
            type="button"
            id="autopilot.browse_backup"
            data-testid="autopilot.browse_backup"
            className="btn btn-secondary btn-compact"
            onClick={(): void => onBrowseFolder("backup_dir")}
          >
            Browse...
          </button>
        </div>

        <label className="field-label" htmlFor="autopilot.access_mode">
          Remote Phone / Laptop Viewing Preset
        </label>
        <select
          id="autopilot.access_mode"
          data-testid="autopilot.access_mode"
          className="input"
          aria-label="Autopilot Server Preset"
          value={config.immich_access_mode}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void =>
            onUpdateConfig({ immich_access_mode: ev.target.value })
          }
        >
          <option value="tailscale">Private Tailnet HTTPS (Tailscale - Recommended)</option>
          <option value="local">This Computer Only (127.0.0.1:2283)</option>
          <option value="cloudflare">Cloudflare Zero-Port Tunnel</option>
          <option value="caddy">Cloud VPS / Custom Domain HTTPS (Caddy)</option>
        </select>

        <div className="check-row">
          <label>
            <input
              id="autopilot.portable_mode"
              data-testid="autopilot.portable_mode"
              type="checkbox"
              aria-label="Store index, transcripts, and offline viewer directly in Archive Folder"
              checked={config.portable_mode}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ portable_mode: ev.target.checked })
              }
            />{" "}
            Keep index, transcripts &amp; standalone HTML viewer inside the Archive Folder (.vaultpilot)
          </label>
          <label>
            <input
              id="autopilot.include_immich"
              data-testid="autopilot.include_immich"
              type="checkbox"
              aria-label="Start Immich photo server read-only"
              checked={config.autopilot_include_immich}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ autopilot_include_immich: ev.target.checked })
              }
            />{" "}
            Also start optional Docker Immich server (leave off to use VaultPilot's built-in Viewer)
          </label>
          <label>
            <input
              id="autopilot.include_backup"
              data-testid="autopilot.include_backup"
              type="checkbox"
              aria-label="Mirror enriched archive to backup folder with SHA-256 verify"
              checked={config.auto_mirror_backup}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ auto_mirror_backup: ev.target.checked })
              }
            />{" "}
            Copy to the backup folder and verify with SHA-256 after enrichment
          </label>
          <label>
            <input
              id="autopilot.confirm_system"
              data-testid="autopilot.confirm_system"
              type="checkbox"
              aria-label="Allow missing prerequisite system installs"
              checked={allowSystem}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onAllowSystemChange(ev.target.checked)
              }
            />{" "}
            Allow VaultPilot to install missing tools (runs winget, brew or apt on this computer)
          </label>
        </div>

        <div className="btn-row">
          <button
            type="button"
            id="autopilot.start_btn"
            data-testid="autopilot.start_btn"
            data-pulse={startPulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            disabled={running}
            onClick={(): void => {
              startPulse.triggerPulse();
              onStartAutopilot();
            }}
          >
            Run Complete 1-Click Autopilot
          </button>
          <button
            type="button"
            id="autopilot.sync_diffs_btn"
            data-testid="autopilot.sync_diffs_btn"
            className="btn btn-secondary"
            disabled={running}
            onClick={onSyncDiffs}
          >
            Process New and Changed Files Only
          </button>
        </div>

        <details open className="more-options-disclosure">
          <summary>Run Controls &amp; Dry Run</summary>
          <div className="btn-row">
            <button
              type="button"
              id="autopilot.dry_run_btn"
              data-testid="autopilot.dry_run_btn"
              className="btn btn-secondary"
              onClick={onDryRun}
            >
              Preview Dry Run
            </button>
            <button
              type="button"
              id="autopilot.export_portable_btn"
              data-testid="autopilot.export_portable_btn"
              className="btn btn-secondary"
              onClick={onExportPortable}
            >
              Export Portable Drive Viewer
            </button>
            <button
              type="button"
              id="autopilot.pause_btn"
              data-testid="autopilot.pause_btn"
              className="btn btn-secondary"
              onClick={(): void => onControl("pause")}
            >
              Pause
            </button>
            <button
              type="button"
              id="autopilot.resume_btn"
              data-testid="autopilot.resume_btn"
              className="btn btn-secondary"
              onClick={(): void => onControl("resume")}
            >
              Resume
            </button>
            <button
              type="button"
              id="autopilot.stop_btn"
              data-testid="autopilot.stop_btn"
              className="btn btn-danger"
              onClick={(): void => onControl("stop")}
            >
              Stop
            </button>
          </div>
        </details>
      </div>

      <div className="surface-panel">
        <h2>Live Autopilot Progress</h2>
        <p id="autopilot-tier-note" className="hint">
          {preflight
            ? `${preflight.recommended.tier_note} Suggested: ${preflight.recommended.vlm_model} + ${preflight.recommended.whisper_model}.`
            : "Checking GPU VRAM tier and local services..."}
        </p>
        <div
          className="progress-track"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progressPct}
        >
          <div id="autopilot-progress-fill" className="progress-fill" style={{ width: `${progressPct}%` }} />
        </div>
        <div id="autopilot-endpoints" className="info-panel">
          <strong>Active Gallery Endpoints</strong>
          <p id="autopilot-endpoint-text" className="hint">
            {endpointSummary}
          </p>
          <div className="btn-row">
            <a
              id="autopilot.open_local"
              data-testid="autopilot.open_local"
              className={`btn btn-secondary${immichHealthy ? "" : " hidden"}`}
              style={immichHealthy ? undefined : { display: "none" }}
              href={immichLocalUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              Open Local Immich
            </a>
            <a
              id="autopilot.open_tailscale"
              data-testid="autopilot.open_tailscale"
              className="btn btn-primary"
              style={tsUrl || needsTsLogin ? undefined : { display: "none" }}
              href={tsUrl || tailscale?.auth_url || "#"}
              target="_blank"
              rel="noopener noreferrer"
            >
              {needsTsLogin ? "Sign in to Tailscale" : "Open Private Tailscale HTTPS"}
            </a>
          </div>
        </div>
        <label className="field-label" htmlFor="autopilot-logs">
          Autopilot Live Log
        </label>
        <RubberBandScroll>
          <pre id="autopilot-logs" className="log-box">
            {logs.length > 0 ? logs.join("\n") : "Ready. Pick an archive folder and click Run Complete 1-Click Autopilot."}
          </pre>
        </RubberBandScroll>
      </div>
    </div>
  );
};
