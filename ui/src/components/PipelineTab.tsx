import React from "react";
import type { TelemetryState } from "../api/types";
import { RubberBandScroll, useConfirmPulse } from "../ui/MotionPrimitives";

export interface PipelineTabProps {
  telemetry?: TelemetryState;
  running: boolean;
  logs: string[];
  onRunAll: () => void;
  onRunDiffs: () => void;
  onDryRun: () => void;
  onUndoSidecars: () => void;
  onControl: (action: "pause" | "resume" | "stop" | "retry_errors") => void;
}

/** Sequential Stage 0..5 pipeline monitor and stage controls. */
export const PipelineTab: React.FC<PipelineTabProps> = ({
  telemetry,
  running,
  logs,
  onRunAll,
  onRunDiffs,
  onDryRun,
  onUndoSidecars,
  onControl,
}) => {
  const runPulse = useConfirmPulse();
  const counts = telemetry?.counts || {};

  return (
    <div className="surface-panel">
      <div className="panel-header">
        <div>
          <h2>Sequential AI Enrichment Pipeline</h2>
          <p className="hint">
            Runs incrementally cleanly on resume: Stage 0 Fast Audit, Stage 1 Dates, Stage 2 Dupes, Stage 3 Whisper, Stage
            4 VLM, Stage 5 XMP and Search.
          </p>
        </div>
        <div className="btn-row">
          <button
            type="button"
            id="pipeline.run_all"
            data-testid="pipeline.run_all"
            data-pulse={runPulse.pulseProps["data-pulse"]}
            className="btn btn-primary ui-pulse-confirm"
            disabled={running}
            onClick={(): void => {
              runPulse.triggerPulse();
              onRunAll();
            }}
          >
            Run Full Pipeline
          </button>
          <button
            type="button"
            id="pipeline.run_diffs"
            data-testid="pipeline.run_diffs"
            className="btn btn-secondary"
            disabled={running}
            onClick={onRunDiffs}
          >
            Process New and Changed Files Only
          </button>
          <button
            type="button"
            id="pipeline.stop"
            data-testid="pipeline.stop"
            className="btn btn-danger"
            onClick={(): void => onControl("stop")}
          >
            Stop
          </button>
        </div>
        <details open className="more-options-disclosure">
          <summary>More options</summary>
          <div className="btn-row">
            <button
              type="button"
              id="pipeline.dry_run_btn"
              data-testid="pipeline.dry_run_btn"
              className="btn btn-secondary"
              onClick={onDryRun}
            >
              Dry Run
            </button>
            <button
              type="button"
              id="pipeline.undo_sidecars"
              data-testid="pipeline.undo_sidecars"
              className="btn btn-secondary"
              onClick={onUndoSidecars}
            >
              Remove Own Sidecars
            </button>
            <button
              type="button"
              id="pipeline.pause"
              data-testid="pipeline.pause"
              className="btn btn-secondary"
              onClick={(): void => onControl("pause")}
            >
              Pause
            </button>
            <button
              type="button"
              id="pipeline.resume"
              data-testid="pipeline.resume"
              className="btn btn-secondary"
              onClick={(): void => onControl("resume")}
            >
              Resume
            </button>
            <button
              type="button"
              id="pipeline.retry_errors"
              data-testid="pipeline.retry_errors"
              className="btn btn-secondary"
              onClick={(): void => onControl("retry_errors")}
            >
              Retry Errors
            </button>
          </div>
        </details>
      </div>

      <div id="stats-grid" className="stats-grid">
        <div className="stat-box">
          <span className="stat-k">Total Files</span>
          <strong id="st-total" className="stat-v">
            {counts.total || 0}
          </strong>
        </div>
        <div className="stat-box">
          <span className="stat-k">Dated</span>
          <strong id="st-dated" className="stat-v">
            {counts.dated || 0}
          </strong>
        </div>
        <div className="stat-box">
          <span className="stat-k">Transcribed</span>
          <strong id="st-transcribed" className="stat-v">
            {counts.transcribed || 0}
          </strong>
        </div>
        <div className="stat-box">
          <span className="stat-k">VLM Captioned</span>
          <strong id="st-captioned" className="stat-v">
            {counts.captioned || 0}
          </strong>
        </div>
        <div className="stat-box">
          <span className="stat-k">XMP Written</span>
          <strong id="st-xmp" className="stat-v">
            {counts.xmp_written || 0}
          </strong>
        </div>
        <div className="stat-box">
          <span className="stat-k">Active Stage</span>
          <strong id="st-stage" className="stat-v">
            {telemetry?.stage || "idle"}
          </strong>
        </div>
      </div>

      <label className="field-label" htmlFor="pipeline-logs">
        Live Orchestrator Output
      </label>
      <RubberBandScroll>
        <pre id="pipeline-logs" className="log-box">
          {logs.length > 0 ? logs.join("\n") : "Ready."}
        </pre>
      </RubberBandScroll>
    </div>
  );
};
