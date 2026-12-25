import React from "react";
import type { AppConfigState, PreflightReport } from "../api/types";
import { RubberBandScroll, useConfirmPulse } from "../ui/MotionPrimitives";

export interface SetupTabProps {
  config: AppConfigState;
  preflight?: PreflightReport;
  logs: string[];
  allowSystem: boolean;
  lockingConfig: boolean;
  onAllowSystemChange: (checked: boolean) => void;
  onUpdateConfig: (patch: Partial<AppConfigState>) => void;
  onBrowseFolder: (field: "archive_dir" | "work_dir") => void;
  onSaveSettings: () => void;
  onApplyRecommended: () => void;
  onRefreshPreflight: () => void;
  onInstallTool: (tool: string, requiresConfirm: boolean) => void;
  onAutoSetup: () => void;
}

/** Source folders, local AI models, and prerequisite auto-installer. */
export const SetupTab: React.FC<SetupTabProps> = ({
  config,
  preflight,
  logs,
  allowSystem,
  lockingConfig,
  onAllowSystemChange,
  onUpdateConfig,
  onBrowseFolder,
  onSaveSettings,
  onApplyRecommended,
  onRefreshPreflight,
  onInstallTool,
  onAutoSetup,
}) => {
  const savePulse = useConfirmPulse();
  const autoSetupPulse = useConfirmPulse();
  const tools = preflight?.tools || {};
  const planMap: Record<string, { requires_confirm: boolean }> = {};
  (preflight?.install_plan || []).forEach((step) => {
    planMap[step.tool] = step;
  });

  return (
    <div className="grid-2">
      <div className="surface-panel">
        <h2>Source &amp; Local Model Configuration</h2>
        <p className="hint">Fine-tune source folders, AI models, and lossless options. Changes sync cleanly with Autopilot.</p>

        <label className="field-label" htmlFor="setup.source_mode">
          Source Mode
        </label>
        <select
          id="setup.source_mode"
          data-testid="setup.source_mode"
          className="input"
          aria-label="Source Mode"
          value={config.source_mode}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void =>
            onUpdateConfig({ source_mode: ev.target.value })
          }
        >
          <option value="local">Local Folder / External Drive (skip rclone)</option>
          <option value="rclone">Cloud Pull via rclone</option>
        </select>

        {config.source_mode === "rclone" && (
          <div id="rclone-remote-wrap">
            <label className="field-label" htmlFor="setup.rclone_remote">
              rclone Remote Path
            </label>
            <input
              id="setup.rclone_remote"
              data-testid="setup.rclone_remote"
              className="input"
              type="text"
              placeholder="remote:archive"
              aria-label="rclone Remote Path"
              value={config.rclone_remote}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ rclone_remote: ev.target.value })
              }
            />
          </div>
        )}

        <label className="field-label" htmlFor="setup.archive_dir">
          Archive Folder (Target / Source)
        </label>
        <div className="input-row">
          <input
            id="setup.archive_dir"
            data-testid="setup.archive_dir"
            className="input"
            type="text"
            placeholder="media-archive"
            aria-label="Archive Folder"
            value={config.archive_dir}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
              onUpdateConfig({ archive_dir: ev.target.value })
            }
          />
          <button
            type="button"
            id="setup.browse_archive"
            data-testid="setup.browse_archive"
            className="btn btn-secondary btn-compact"
            onClick={(): void => onBrowseFolder("archive_dir")}
          >
            Browse...
          </button>
        </div>

        <label className="field-label" htmlFor="setup.work_dir">
          SSD Index &amp; Cache Folder
        </label>
        <div className="input-row">
          <input
            id="setup.work_dir"
            data-testid="setup.work_dir"
            className="input"
            type="text"
            placeholder=".vaultpilot/work"
            aria-label="SSD Index Folder"
            value={config.work_dir}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
              onUpdateConfig({ work_dir: ev.target.value })
            }
          />
          <button
            type="button"
            id="setup.browse_work"
            data-testid="setup.browse_work"
            className="btn btn-secondary btn-compact"
            onClick={(): void => onBrowseFolder("work_dir")}
          >
            Browse...
          </button>
        </div>

        <div className="grid-2-tight">
          <div>
            <label className="field-label" htmlFor="setup.vlm_model">
              Local Vision Model
            </label>
            <input
              id="setup.vlm_model"
              data-testid="setup.vlm_model"
              className="input"
              type="text"
              aria-label="Local Vision Model"
              value={config.vlm_model}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ vlm_model: ev.target.value })
              }
            />
          </div>
          <div>
            <label className="field-label" htmlFor="setup.whisper_model">
              Whisper Model
            </label>
            <input
              id="setup.whisper_model"
              data-testid="setup.whisper_model"
              className="input"
              type="text"
              aria-label="Whisper Model"
              value={config.whisper_model}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ whisper_model: ev.target.value })
              }
            />
          </div>
        </div>

        <label className="field-label" htmlFor="setup.caption_language">
          Caption Language
        </label>
        <select
          id="setup.caption_language"
          data-testid="setup.caption_language"
          className="input"
          aria-label="Caption Language"
          value={config.caption_language}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void =>
            onUpdateConfig({ caption_language: ev.target.value })
          }
        >
          <option value="en">English (en)</option>
          <option value="es">Spanish (es)</option>
          <option value="de">German (de)</option>
        </select>

        <div className="check-row">
          <label>
            <input
              id="setup.portable_mode"
              data-testid="setup.portable_mode"
              type="checkbox"
              aria-label="Store index and prompts inside archive folder when work folder is blank"
              checked={config.portable_mode}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ portable_mode: ev.target.checked })
              }
            />{" "}
            Self-contained drive mode (store DB &amp; viewer inside &lt;Archive&gt;/.vaultpilot)
          </label>
          <label>
            <input
              id="setup.enable_whisper"
              data-testid="setup.enable_whisper"
              type="checkbox"
              aria-label="Enable Whisper video transcripts"
              checked={config.enable_whisper}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ enable_whisper: ev.target.checked })
              }
            />{" "}
            Enable Whisper video transcripts
          </label>
          <label>
            <input
              id="setup.write_exif"
              data-testid="setup.write_exif"
              type="checkbox"
              aria-label="Write inferred dates back into EXIF tags"
              checked={config.write_exif_dates}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ write_exif_dates: ev.target.checked })
              }
            />{" "}
            Write inferred folder dates into EXIF metadata
          </label>
          <label>
            <input
              id="setup.enable_lossless"
              data-testid="setup.enable_lossless"
              type="checkbox"
              aria-label="Optional 0%-loss JPEG optimize"
              checked={config.enable_lossless_jpeg}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ enable_lossless_jpeg: ev.target.checked })
              }
            />{" "}
            Lossless JPEG Huffman optimize via jpegtran (0% quality loss)
          </label>
          <label>
            <input
              id="setup.merge_sidecars"
              data-testid="setup.merge_sidecars"
              type="checkbox"
              aria-label="Merge existing non-VaultPilot XMP sidecars safely via exiftool"
              checked={config.merge_existing_sidecars}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void =>
                onUpdateConfig({ merge_existing_sidecars: ev.target.checked })
              }
            />{" "}
            Merge existing non-VaultPilot XMP sidecars safely
          </label>
        </div>

        <div className="btn-row">
          <button
            type="button"
            id="setup.save_config"
            data-testid="setup.save_config"
            data-pulse={savePulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            disabled={lockingConfig}
            onClick={(): void => {
              savePulse.triggerPulse();
              onSaveSettings();
            }}
          >
            Save Settings
          </button>
          <button
            type="button"
            id="setup.apply_recommended"
            data-testid="setup.apply_recommended"
            className="btn btn-secondary"
            disabled={lockingConfig}
            onClick={onApplyRecommended}
          >
            Apply GPU Recommendation
          </button>
          <button
            type="button"
            id="setup.refresh_preflight"
            data-testid="setup.refresh_preflight"
            className="btn btn-secondary"
            onClick={onRefreshPreflight}
          >
            Re-check Tools
          </button>
        </div>
      </div>

      <div className="surface-panel">
        <h2>Prerequisite Auto-Installer &amp; Model Pull</h2>
        <p id="tier-recommendation" className="hint">
          {preflight?.recommended.tier_note || "Checking hardware VRAM recommendation..."}
        </p>
        <div id="tools-list" className="tools-list">
          {Object.entries(tools).map(([toolName, meta]) => {
            const present = Boolean(meta.present);
            const plan = planMap[toolName];
            return (
              <div key={toolName} className="tool-row">
                <span>{`${toolName}: ${present ? "Ready" : "Missing"}`}</span>
                {!present && plan && (
                  <button
                    type="button"
                    data-testid="setup.install_tool_btn"
                    aria-label={`Install ${toolName}`}
                    className="btn btn-secondary"
                    onClick={(): void => onInstallTool(toolName, plan.requires_confirm)}
                  >
                    {plan.requires_confirm ? "Install (System)" : "Install"}
                  </button>
                )}
              </div>
            );
          })}
        </div>
        <div className="check-row">
          <label>
            <input
              id="setup.confirm_system"
              data-testid="setup.confirm_system"
              type="checkbox"
              aria-label="Allow system-level installs such as Docker and Tailscale"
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
            id="setup.auto_setup"
            data-testid="setup.auto_setup"
            data-pulse={autoSetupPulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            onClick={(): void => {
              autoSetupPulse.triggerPulse();
              onAutoSetup();
            }}
          >
            Auto-Setup Tools &amp; Pull AI Models
          </button>
        </div>
        <RubberBandScroll>
          <pre id="setup-logs" className="log-box">
            {logs.length > 0 ? logs.join("\n") : "Ready for automatic setup."}
          </pre>
        </RubberBandScroll>
      </div>
    </div>
  );
};
