import React, { useEffect, useRef, useState } from "react";
import { buildMediaUrl, buildSubtitleUrl } from "../api/client";
import type { MediaDetailItem, TranscriptSegment } from "../api/types";
import { RubberBandScroll, useConfirmPulse } from "../ui/MotionPrimitives";

export interface MediaViewerModalProps {
  item: MediaDetailItem | null;
  offline: boolean;
  onClose: () => void;
  onOpenLocation: (relPath: string) => void;
  onSaveMetadata: (
    relPath: string,
    patch: { people: string[]; tags: string[]; summary: string; event_type: string }
  ) => Promise<void>;
}

function formatClockTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatBytes(sizeBytes: number): string {
  if (!sizeBytes) return "unknown";
  if (sizeBytes < 1024 * 1024) return `${(sizeBytes / 1024).toFixed(1)} KB`;
  return `${(sizeBytes / (1024 * 1024)).toFixed(2)} MB`;
}

/** Built-in media player, closed-captioned transcript navigator, and editable metadata inspector. */
export const MediaViewerModal: React.FC<MediaViewerModalProps> = ({
  item,
  offline,
  onClose,
  onOpenLocation,
  onSaveMetadata,
}) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const copyPulse = useConfirmPulse();
  const savePulse = useConfirmPulse();

  const [currentSec, setCurrentSec] = useState<number>(0);
  const [cueFilter, setCueFilter] = useState<string>("");
  const [peopleText, setPeopleText] = useState<string>("");
  const [tagsText, setTagsText] = useState<string>("");
  const [summaryText, setSummaryText] = useState<string>("");
  const [eventType, setEventType] = useState<string>("everyday");
  const [saving, setSaving] = useState<boolean>(false);

  useEffect(() => {
    if (!item) return;
    setCurrentSec(0);
    setCueFilter("");
    setPeopleText((item.people || []).join(", "));
    setTagsText((item.vlm?.tags || []).join(", "));
    setSummaryText(item.vlm?.summary || "");
    setEventType(item.vlm?.event_type || "everyday");
  }, [item]);

  if (!item) return null;

  const tech = item.media_meta || {};
  const dims = tech.width && tech.height ? `${tech.width}x${tech.height}` : "";
  const durationLabel = tech.duration_sec ? `${tech.duration_sec}s` : "";
  const camLabel = [tech.camera_make, tech.camera_model].filter(Boolean).join(" ");
  const segments = item.transcript_segments || [];
  const filteredSegments = cueFilter.trim()
    ? segments.filter((seg: TranscriptSegment): boolean =>
        seg.text.toLowerCase().includes(cueFilter.trim().toLowerCase())
      )
    : segments;

  const seekToSegment = (startSec: number): void => {
    const vid = videoRef.current;
    if (!vid) return;
    vid.currentTime = startSec;
    void vid.play().catch((): void => {});
  };

  const handleCopyTranscript = async (): Promise<void> => {
    const text = item.transcript_text || segments.map((seg) => seg.text).join(" ");
    if (!text) return;
    copyPulse.triggerPulse();
    try {
      await navigator.clipboard?.writeText(text);
    } catch {
      // Ignore clipboard permission limits in restricted or headless browsers.
    }
  };

  const handleSave = async (): Promise<void> => {
    setSaving(true);
    savePulse.triggerPulse();
    try {
      const people = peopleText
        .split(",")
        .map((v) => v.trim())
        .filter(Boolean);
      const tags = tagsText
        .split(",")
        .map((v) => v.trim().toLowerCase())
        .filter(Boolean);
      await onSaveMetadata(item.rel_path, {
        people,
        tags,
        summary: summaryText,
        event_type: eventType,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="ui-focus-scrim" role="dialog" aria-modal="true" aria-label={`Inspect ${item.rel_path}`}>
      <div className="surface-panel ui-mask-reveal viewer-dialog">
        <div className="viewer-head">
          <div>
            <h2>{item.rel_path}</h2>
            <p className="hint">
              {[item.date_iso || "unknown date", dims, durationLabel, tech.codec || "", camLabel]
                .filter(Boolean)
                .join(" | ")}
            </p>
          </div>
          <div className="btn-row">
            <button
              type="button"
              data-testid="viewer.open_folder_btn"
              className="btn btn-secondary btn-compact"
              onClick={(): void => onOpenLocation(item.rel_path)}
            >
              Open Folder
            </button>
            <button
              type="button"
              id="viewer.close_btn"
              data-testid="viewer.close_btn"
              className="btn btn-secondary btn-compact"
              onClick={onClose}
            >
              Close
            </button>
          </div>
        </div>

        <div className="viewer-grid">
          <div className="viewer-stage">
            {item.media_type === "video" ? (
              offline ? (
                <div className="info-panel">
                  <strong>Preview Demo Video Mode</strong>
                  <p className="hint">
                    When connected to a local VaultPilot session or portable USB viewer, videos stream natively with synchronized closed captions.
                  </p>
                </div>
              ) : (
                <video
                  ref={videoRef}
                  className="viewer-video"
                  controls
                  preload="metadata"
                  src={buildMediaUrl(item.rel_path)}
                  onTimeUpdate={(ev: React.SyntheticEvent<HTMLVideoElement>): void =>
                    setCurrentSec(ev.currentTarget.currentTime)
                  }
                >
                  <track
                    kind="captions"
                    label="Transcript Captions"
                    srcLang="en"
                    src={buildSubtitleUrl(item.rel_path)}
                    default
                  />
                </video>
              )
            ) : offline ? (
              <div className="info-panel">
                <strong>Static Demo Preview</strong>
                <p className="hint">Open your local archive or portable HTML viewer to display full-resolution photos.</p>
              </div>
            ) : (
              <img className="viewer-photo" src={buildMediaUrl(item.rel_path)} alt={item.rel_path} />
            )}

            <div className="info-panel mt-12">
              <div className="panel-header">
                <strong>Transcript &amp; Video Captions</strong>
                {Boolean(item.transcript_text || segments.length > 0) && (
                  <button
                    type="button"
                    data-testid="viewer.copy_transcript_btn"
                    data-pulse={copyPulse.pulseProps["data-pulse"]}
                    className="btn btn-secondary btn-compact ui-pulse-confirm"
                    onClick={(): void => {
                      void handleCopyTranscript();
                    }}
                  >
                    Copy Transcript
                  </button>
                )}
              </div>
              {segments.length > 0 && (
                <input
                  type="search"
                  data-testid="viewer.transcript_filter"
                  className="input mt-8"
                  placeholder="Jump to spoken words in transcript..."
                  aria-label="Filter spoken transcript lines"
                  value={cueFilter}
                  onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setCueFilter(ev.target.value)}
                />
              )}
              <RubberBandScroll className="transcript-list mt-8">
                {filteredSegments.length > 0 ? (
                  filteredSegments.map((seg, idx) => {
                    const active = currentSec >= seg.start && currentSec <= seg.end;
                    return (
                      <button
                        key={`${seg.start}-${idx}`}
                        type="button"
                        data-testid="viewer.cue_btn"
                        className={`cue-btn${active ? " active" : ""}`}
                        onClick={(): void => seekToSegment(seg.start)}
                      >
                        <span className="cue-time">{formatClockTime(seg.start)}</span>
                        <span>{seg.text}</span>
                      </button>
                    );
                  })
                ) : (
                  <p className="hint">{item.transcript_text || "No spoken transcript stored for this item."}</p>
                )}
              </RubberBandScroll>
            </div>
          </div>

          <div className="viewer-meta-pane">
            <h3>People, Tags &amp; AI Metadata</h3>
            <label className="field-label" htmlFor="viewer.people_input">
              People / Faces (comma separated)
            </label>
            <input
              id="viewer.people_input"
              data-testid="viewer.people_input"
              className="input"
              type="text"
              placeholder="Alex, Dana"
              value={peopleText}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setPeopleText(ev.target.value)}
            />

            <label className="field-label" htmlFor="viewer.tags_input">
              Tags (comma separated)
            </label>
            <input
              id="viewer.tags_input"
              data-testid="viewer.tags_input"
              className="input"
              type="text"
              placeholder="birthday, outdoor, cake"
              value={tagsText}
              onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => setTagsText(ev.target.value)}
            />

            <label className="field-label" htmlFor="viewer.summary_input">
              Summary Caption
            </label>
            <textarea
              id="viewer.summary_input"
              data-testid="viewer.summary_input"
              className="input"
              rows={2}
              value={summaryText}
              onChange={(ev: React.ChangeEvent<HTMLTextAreaElement>): void => setSummaryText(ev.target.value)}
            />

            <label className="field-label" htmlFor="viewer.event_select">
              Event Type
            </label>
            <select
              id="viewer.event_select"
              data-testid="viewer.event_select"
              className="input"
              value={eventType}
              onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void => setEventType(ev.target.value)}
            >
              <option value="everyday">Everyday</option>
              <option value="birthday">Birthday</option>
              <option value="holiday">Holiday</option>
              <option value="wedding">Wedding</option>
              <option value="vacation">Vacation</option>
              <option value="school">School</option>
              <option value="sports">Sports</option>
              <option value="portrait">Portrait</option>
              <option value="unknown">Unknown</option>
            </select>

            <div className="btn-row">
              <button
                type="button"
                id="viewer.save_meta_btn"
                data-testid="viewer.save_meta_btn"
                data-pulse={savePulse.pulseProps["data-pulse"]}
                className="btn btn-primary ui-pulse-confirm"
                disabled={saving}
                onClick={(): void => {
                  void handleSave();
                }}
              >
                {saving ? "Saving..." : "Save Metadata & Update Sidecar"}
              </button>
            </div>

            <div className="info-panel mt-12">
              <strong>Stored File &amp; Sidecar Metadata</strong>
              {item.vlm?.detailed_description && <p className="hint mt-8">{item.vlm.detailed_description}</p>}
              {Boolean(item.vlm?.ocr_text && item.vlm.ocr_text.length > 0) && (
                <p className="hint">{`Visible Text (OCR): ${item.vlm?.ocr_text?.join("; ")}`}</p>
              )}
              <div className="hint">{`Size: ${formatBytes(item.size_bytes)} | Date source: ${item.date_source || "unknown"}`}</div>
              {item.dup_group && <div className="hint">{`Duplicate Group: ${item.dup_group}`}</div>}
              {item.sha256 && <div className="hint">{`SHA-256: ${item.sha256.slice(0, 16)}...`}</div>}
              <div className="tag-row">
                <span className="tag-chip">{item.sidecars?.xmp ? ".xmp sidecar saved" : ".xmp pending"}</span>
                {item.media_type === "video" && (
                  <>
                    <span className="tag-chip">{item.sidecars?.srt ? ".srt captions saved" : ".srt none"}</span>
                    <span className="tag-chip">{item.sidecars?.vtt ? ".vtt subtitles saved" : ".vtt none"}</span>
                  </>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
