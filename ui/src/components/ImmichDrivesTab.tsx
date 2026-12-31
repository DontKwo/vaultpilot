import React, { useState } from "react";
import type { AppConfigState, StorageHealthReport, TailscaleStatus } from "../api/types";
import { RubberBandScroll, useConfirmPulse } from "../ui/MotionPrimitives";

export interface ImmichDrivesTabProps {
  config: AppConfigState;
  tailscale?: TailscaleStatus;
  immichHealthy: boolean;
  immichStatusOverride: string;
  storageHealth?: StorageHealthReport;
  logs: string[];
  onUpdateConfig: (patch: Partial<AppConfigState>) => void;
  onBrowseFolder: (field: "immich_dir" | "backup_dir") => void;
  onGenerateCompose: () => void;
  onStartStack: () => void;
  onPublishTailscale: () => void;
  onInspectDrives: () => void;
  onExportPortable: (copyBinaries: boolean) => void;
  onMirrorBackup: (verifyHashes: boolean) => void;
  onVerifyBackup: () => void;
  onFormatPreview: (drive: string, fs: string, label: string) => void;
  onFormatExecute: (drive: string, fs: string, label: string, token: string, confirmed: boolean) => void;
}

/** Immich read-only compose host, remote HTTPS access, drive health, and verified backup mirroring. */
export const ImmichDrivesTab: React.FC<ImmichDrivesTabProps> = ({
  config,
  tailscale,
  immichHealthy,
  immichStatusOverride,
  storageHealth,
  logs,
  onUpdateConfig,
  onBrowseFolder,
  onGenerateCompose,
  onStartStack,
  onPublishTailscale,
  onInspectDrives,
  onExportPortable,
  onMirrorBackup,
  onVerifyBackup,
  onFormatPreview,
  onFormatExecute,
}) => {
  const startPulse = useConfirmPulse();
  const mirrorPulse = useConfirmPulse();
  const [copyDriveApp, setCopyDriveApp] = useState<boolean>(false);
  const [verifyMirror, setVerifyMirror] = useState<boolean>(false);
  const [formatDrive, setFormatDrive] = useState<string>("");
  const [formatFs, setFormatFs] = useState<string>("exfat");
  const [formatLabel, setFormatLabel] = useState<string>("VaultArchive");
  const [formatToken, setFormatToken] = useState<string>("");
  const [formatConfirm, setFormatConfirm] = useState<boolean>(false);

  const immichStatusText =
    immichStatusOverride ||
    (tailscale?.running && tailscale.dns_name
      ? `Immich ${immichHealthy ? "is live at http://localhost:2283" : "compose ready"} and Tailnet HTTPS is https://${tailscale.dns_name}.`
      : "Generate compose or start Immich containers to publish your library.");

  const warnings = storageHealth?.warnings || [];
  const volumes = storageHealth?.volumes || [];

  return (
    <div className="grid-2">
      <div className="surface-panel">
        <h2>Immich Server &amp; Remote Access</h2>
        <p className="hint">Mounts your archive read-only (:ro) in Docker and publishes over private Tailscale HTTPS or Cloudflare/Caddy.</p>

        <label className="field-label" htmlFor="immich.compose_dir">
          Immich Compose Directory (Internal SSD)
        </label>
        <div className="input-row">
          <input
            id="immich.compose_dir"
            data-testid="immich.compose_dir"
            className="input"
            type="text"
            placeholder=".vaultpilot/immich"
            aria-label="Immich Compose Directory"
            value={config.immich_dir}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
              onUpdateConfig({ immich_dir: ev.target.value })
            }
          />
          <button
            type="button"
            id="immich.browse_compose"
            data-testid="immich.browse_compose"
            className="btn btn-secondary btn-compact"
            onClick={(): void => onBrowseFolder("immich_dir")}
          >
            Browse...
          </button>
        </div>

        <label className="field-label" htmlFor="immich.access_mode">
          Server Access Preset
        </label>
        <select
          id="immich.access_mode"
          data-testid="immich.access_mode"
          className="input"
          aria-label="Server Access Preset"
          value={config.immich_access_mode}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void =>
            onUpdateConfig({ immich_access_mode: ev.target.value })
          }
        >
          <option value="tailscale">Private Tailnet HTTPS (Tailscale - Recommended)</option>
          <option value="local">Local Computer Only (127.0.0.1:2283)</option>
          <option value="cloudflare">Cloudflare Zero-Port Tunnel</option>
          <option value="caddy">Cloud VPS / Domain HTTPS (Caddy)</option>
        </select>

        {config.immich_access_mode === "caddy" && (
          <div id="immich-domain-wrap">
            <label className="field-label" htmlFor="immich.domain">
              Custom Domain (for Caddy HTTPS)
            </label>
            <input
              id="immich.domain"
              data-testid="immich.domain"
              className="input"
              type="text"
              placeholder="photos.example.com"
              aria-label="Custom Domain"
              value={config.immich_domain}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ immich_domain: ev.target.value })
              }
            />
          </div>
        )}

        {config.immich_access_mode === "cloudflare" && (
          <div id="immich-cloudflare-wrap">
            <label className="field-label" htmlFor="immich.cloudflare_token">
              Cloudflare Tunnel Token
            </label>
            <input
              id="immich.cloudflare_token"
              data-testid="immich.cloudflare_token"
              className="input"
              type="password"
              autoComplete="off"
              placeholder={config.cloudflare_tunnel_token_set ? "Token saved. Type a new one to replace it." : "Paste tunnel token"}
              aria-label="Cloudflare Tunnel Token"
              value={config.cloudflare_tunnel_token}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ cloudflare_tunnel_token: ev.target.value })
              }
            />
          </div>
        )}

        <label className="field-label" htmlFor="immich.api_url">
          Immich Server URL (for caption sync)
        </label>
        <input
          id="immich.api_url"
          data-testid="immich.api_url"
          className="input"
          type="text"
          placeholder="127.0.0.1:2283"
          aria-label="Immich Server URL"
          value={config.immich_url}
          onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
            onUpdateConfig({ immich_url: ev.target.value })
          }
        />

        <label className="field-label" htmlFor="immich.api_key">
          Immich API Key (optional caption sync)
        </label>
        <input
          id="immich.api_key"
          data-testid="immich.api_key"
          className="input"
          type="password"
          autoComplete="off"
          placeholder={config.immich_api_key_set ? "API key saved. Type a new one to replace it." : "Paste Immich API key"}
          aria-label="Immich API Key"
          value={config.immich_api_key}
          onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
            onUpdateConfig({ immich_api_key: ev.target.value })
          }
        />

        <div className="check-row">
          <label>
            <input
              id="immich.write_captions"
              data-testid="immich.write_captions"
              type="checkbox"
              aria-label="Push AI descriptions into Immich asset descriptions"
              checked={config.write_immich_captions}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ write_immich_captions: ev.target.checked })
              }
            />{" "}
            Push AI descriptions into Immich asset descriptions
          </label>
        </div>

        <div className="btn-row">
          <button
            type="button"
            id="immich.generate_compose"
            data-testid="immich.generate_compose"
            className="btn btn-secondary"
            onClick={onGenerateCompose}
          >
            Generate Compose
          </button>
          <button
            type="button"
            id="immich.start_stack"
            data-testid="immich.start_stack"
            data-pulse={startPulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            onClick={(): void => {
              startPulse.triggerPulse();
              onStartStack();
            }}
          >
            Start Immich Server
          </button>
          <button
            type="button"
            id="immich.tailscale_serve"
            data-testid="immich.tailscale_serve"
            className="btn btn-secondary"
            onClick={onPublishTailscale}
          >
            Publish on Tailscale
          </button>
        </div>

        <div id="immich-summary" className="info-panel mt-12">
          <strong>Immich Status</strong>
          <p id="immich-status-text" className="hint">
            {immichStatusText}
          </p>
        </div>
      </div>

      <div className="surface-panel">
        <h2>Drive health, backup copy and formatting</h2>
        <p className="hint">Inspect volumes before copying 500 GB archives, format spare non-OS drives safely, or copy verified backups.</p>
        <div className="btn-row">
          <button
            type="button"
            id="storage.refresh_drives"
            data-testid="storage.refresh_drives"
            className="btn btn-secondary"
            onClick={onInspectDrives}
          >
            Inspect Drives
          </button>
          <button
            type="button"
            id="storage.export_portable_btn"
            data-testid="storage.export_portable_btn"
            className="btn btn-primary"
            onClick={(): void => onExportPortable(copyDriveApp)}
          >
            Make Drive All-in-One Portable
          </button>
        </div>
        <div className="check-row">
          <label>
            <input
              id="storage.copy_drive_app"
              data-testid="storage.copy_drive_app"
              type="checkbox"
              aria-label="Copy VaultPilot app binaries onto the external drive when packaged"
              checked={copyDriveApp}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setCopyDriveApp(ev.target.checked)}
            />{" "}
            Copy packaged VaultPilot desktop executable onto drive (.vaultpilot/bin)
          </label>
        </div>

        {warnings.length > 0 && (
          <div id="storage-warnings" className="warn-box mt-8">
            {warnings.join(" ")}
          </div>
        )}

        <div id="storage-drives" className="drives-list mt-8">
          {volumes.length === 0 ? (
            <p className="empty-state">Click Inspect Drives to check filesystems and free capacity.</p>
          ) : (
            volumes.map((vol) => (
              <div key={vol.drive} className="drive-row">
                <div className="drive-row-head">
                  <strong>{`${vol.drive} ${vol.label ? `(${vol.label})` : ""}`}</strong>
                  <span className={vol.is_system ? "pill pill-warn" : "pill pill-safe"}>
                    {vol.is_system ? `OS Protected · ${vol.filesystem}` : vol.filesystem}
                  </span>
                </div>
                <div className="hint">{`${vol.free_gb} GB free of ${vol.total_gb} GB total`}</div>
              </div>
            ))
          )}
        </div>

        <hr className="divider-line" />
        <label className="field-label" htmlFor="storage.backup_dir">
          Backup Drive Folder
        </label>
        <div className="input-row">
          <input
            id="storage.backup_dir"
            data-testid="storage.backup_dir"
            className="input"
            type="text"
            placeholder="backup-archive"
            aria-label="Backup Drive Folder"
            value={config.backup_dir}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
              onUpdateConfig({ backup_dir: ev.target.value })
            }
          />
          <button
            type="button"
            id="storage.browse_backup"
            data-testid="storage.browse_backup"
            className="btn btn-secondary btn-compact"
            onClick={(): void => onBrowseFolder("backup_dir")}
          >
            Browse...
          </button>
        </div>
        <p className="hint">Copies new and changed files. Never deletes anything from the backup.</p>
        <div className="check-row">
          <label>
            <input
              id="storage.verify_mirror"
              data-testid="storage.verify_mirror"
              type="checkbox"
              aria-label="Verify SHA-256 hashes after mirror"
              checked={verifyMirror}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setVerifyMirror(ev.target.checked)}
            />{" "}
            Verify SHA-256 checksums after copy
          </label>
        </div>
        <div className="btn-row">
          <button
            type="button"
            id="storage.mirror_btn"
            data-testid="storage.mirror_btn"
            data-pulse={mirrorPulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            onClick={(): void => {
              mirrorPulse.triggerPulse();
              onMirrorBackup(verifyMirror);
            }}
          >
            Copy Archive to Backup
          </button>
          <button
            type="button"
            id="storage.verify_btn"
            data-testid="storage.verify_btn"
            className="btn btn-secondary"
            onClick={onVerifyBackup}
          >
            Verify Backup SHA-256
          </button>
        </div>

        <hr className="divider-line" />
        <h3>Guarded Non-System Volume Format</h3>
        <div className="warn-box">
          Erases every file on the selected drive. Windows only. VaultPilot refuses the system drive and any drive that
          holds your archive, backup, work or Immich folder.
        </div>
        <div className="grid-2-tight">
          <div>
            <label className="field-label" htmlFor="storage.format_drive">
              Format Target Drive
            </label>
            <input
              id="storage.format_drive"
              data-testid="storage.format_drive"
              className="input"
              type="text"
              list="non-system-drives"
              placeholder="E:"
              aria-label="Format Target Drive"
              value={formatDrive}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setFormatDrive(ev.target.value)}
            />
            <datalist id="non-system-drives">
              {volumes
                .filter((vol) => !vol.is_system)
                .map((vol) => (
                  <option key={vol.drive} value={vol.drive} />
                ))}
            </datalist>
          </div>
          <div>
            <label className="field-label" htmlFor="storage.format_fs">
              Filesystem
            </label>
            <select
              id="storage.format_fs"
              data-testid="storage.format_fs"
              className="input"
              aria-label="Format Filesystem"
              value={formatFs}
              onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void => setFormatFs(ev.target.value)}
            >
              <option value="exfat">exFAT (Windows + Mac portable)</option>
              <option value="ntfs">NTFS (Windows best)</option>
              <option value="ext4">ext4 (Linux server)</option>
              <option value="apfs">APFS (macOS best)</option>
            </select>
          </div>
        </div>
        <div className="grid-2-tight">
          <div>
            <label className="field-label" htmlFor="storage.format_label">
              Volume Label
            </label>
            <input
              id="storage.format_label"
              data-testid="storage.format_label"
              className="input"
              type="text"
              aria-label="Volume Label"
              value={formatLabel}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setFormatLabel(ev.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="storage.format_token">
              Confirmation Token
            </label>
            <input
              id="storage.format_token"
              data-testid="storage.format_token"
              className="input"
              type="text"
              placeholder="Run Preview first..."
              aria-label="Format Confirm Token"
              value={formatToken}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setFormatToken(ev.target.value)}
            />
          </div>
        </div>
        <div className="check-row">
          <label>
            <input
              id="storage.format_confirm"
              data-testid="storage.format_confirm"
              type="checkbox"
              aria-label="Confirm permanent volume erase"
              checked={formatConfirm}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setFormatConfirm(ev.target.checked)}
            />{" "}
            Confirm permanent erase of selected non-OS drive
          </label>
        </div>
        <div className="btn-row">
          <button
            type="button"
            id="storage.format_preview"
            data-testid="storage.format_preview"
            className="btn btn-secondary"
            onClick={(): void => onFormatPreview(formatDrive, formatFs, formatLabel)}
          >
            Preview Format Plan
          </button>
          <button
            type="button"
            id="storage.format_execute"
            data-testid="storage.format_execute"
            className="btn btn-danger"
            onClick={(): void => onFormatExecute(formatDrive, formatFs, formatLabel, formatToken, formatConfirm)}
          >
            Execute Volume Format
          </button>
        </div>
        <RubberBandScroll>
          <pre id="storage-logs" className="log-box">
            {logs.length > 0 ? logs.join("\n") : "Ready for storage checks and non-blocking backup sync."}
          </pre>
        </RubberBandScroll>
      </div>
    </div>
  );
};
