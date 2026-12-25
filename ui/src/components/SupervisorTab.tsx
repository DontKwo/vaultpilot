import React, { useState } from "react";
import { loadRemoteCompanionSettings, saveRemoteCompanionSettings } from "../api/client";
import type { PromptTemplates, TelemetryState } from "../api/types";
import { useConfirmPulse } from "../ui/MotionPrimitives";

export interface SupervisorTabProps {
  prompts: PromptTemplates;
  telemetry?: TelemetryState;
  bridgeUrl: string;
  offline: boolean;
  onPromptsChange: (patch: Partial<PromptTemplates>) => void;
  onSavePrompts: () => void;
  onResetPrompts: () => void;
  onToggleBridge: () => void;
  onRemoteHostSaved: (msg: string) => void;
}

/** Local VLM prompt editor, sanitized Agent Bridge HTTP toggle, and remote companion settings. */
export const SupervisorTab: React.FC<SupervisorTabProps> = ({
  prompts,
  telemetry,
  bridgeUrl,
  offline,
  onPromptsChange,
  onSavePrompts,
  onResetPrompts,
  onToggleBridge,
  onRemoteHostSaved,
}) => {
  const savePulse = useConfirmPulse();
  const initialRemote = loadRemoteCompanionSettings();
  const [remoteUrl, setRemoteUrl] = useState<string>(initialRemote.url);
  const [remoteToken, setRemoteToken] = useState<string>(initialRemote.token);

  return (
    <div className="grid-2">
      <div className="surface-panel">
        <h2>Caption prompt</h2>
        <p className="hint">
          Cloud AI assistants can inspect sanitized counts and refine these prompt templates without touching media or
          filenames.
        </p>

        <label className="field-label" htmlFor="supervisor.prompt_system">
          System Prompt
        </label>
        <textarea
          id="supervisor.prompt_system"
          data-testid="supervisor.prompt_system"
          className="input textarea"
          rows={4}
          aria-label="System Prompt"
          value={prompts.system_prompt}
          onChange={(ev: React.ChangeEvent<HTMLTextAreaElement>): void =>
            onPromptsChange({ system_prompt: ev.target.value })
          }
        />

        <label className="field-label" htmlFor="supervisor.prompt_user">
          User Prompt Template
        </label>
        <textarea
          id="supervisor.prompt_user"
          data-testid="supervisor.prompt_user"
          className="input textarea"
          rows={8}
          aria-label="User Prompt Template"
          value={prompts.user_prompt}
          onChange={(ev: React.ChangeEvent<HTMLTextAreaElement>): void =>
            onPromptsChange({ user_prompt: ev.target.value })
          }
        />

        <div className="btn-row">
          <button
            type="button"
            id="supervisor.save_prompts"
            data-testid="supervisor.save_prompts"
            data-pulse={savePulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            onClick={(): void => {
              savePulse.triggerPulse();
              onSavePrompts();
            }}
          >
            Save Prompts
          </button>
          <button
            type="button"
            id="supervisor.reset_prompts"
            data-testid="supervisor.reset_prompts"
            className="btn btn-secondary"
            onClick={onResetPrompts}
          >
            Reset to Defaults
          </button>
          <button
            type="button"
            id="supervisor.toggle_bridge"
            data-testid="supervisor.toggle_bridge"
            className="btn btn-secondary"
            onClick={onToggleBridge}
          >
            {bridgeUrl ? "Stop Airgap HTTP Bridge" : "Start Airgap HTTP Bridge"}
          </button>
        </div>

        <pre id="supervisor-bridge-info" className="log-box">
          {bridgeUrl
            ? `Active at ${bridgeUrl} (zero media/path endpoints).`
            : "Bridge stopped. Allowed routes: GET /health, GET /status, GET|POST /prompts, POST /control."}
        </pre>

        <details className="more-options-disclosure" open={offline}>
          <summary>Remote Companion Host (Web / Android)</summary>
          <p className="hint">
            Pair Web or Android with your desktop VaultPilot daemon over private Tailscale HTTPS instead of sample preview
            mode.
          </p>
          <label className="field-label" htmlFor="supervisor.remote_url">
            Desktop / Tailnet Host URL
          </label>
          <input
            id="supervisor.remote_url"
            data-testid="supervisor.remote_url"
            className="input"
            type="url"
            placeholder="https://desktop.example.ts.net"
            value={remoteUrl}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setRemoteUrl(ev.target.value)}
          />
          <label className="field-label" htmlFor="supervisor.remote_token">
            Session Token (X-VaultPilot-Token)
          </label>
          <input
            id="supervisor.remote_token"
            data-testid="supervisor.remote_token"
            className="input"
            type="password"
            autoComplete="off"
            placeholder="Paste session token"
            value={remoteToken}
            onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setRemoteToken(ev.target.value)}
          />
          <div className="btn-row">
            <button
              type="button"
              id="supervisor.save_remote_btn"
              data-testid="supervisor.save_remote_btn"
              className="btn btn-secondary"
              onClick={(): void => {
                saveRemoteCompanionSettings(remoteUrl, remoteToken);
                onRemoteHostSaved(
                  remoteUrl.trim() ? `Remote companion host saved: ${remoteUrl.trim()}` : "Switched back to local / sample preview mode."
                );
              }}
            >
              Save Companion Connection
            </button>
          </div>
        </details>
      </div>

      <div className="surface-panel">
        <h2>What an AI agent can see</h2>
        <p className="hint">
          Exact output exposed by <code>vaultpilot supervisor status</code>. Zero paths, filenames, names, OCR, or
          transcripts leave this device.
        </p>
        <pre id="supervisor-json" className="log-box">
          {JSON.stringify(telemetry || {}, null, 2)}
        </pre>
      </div>
    </div>
  );
};
