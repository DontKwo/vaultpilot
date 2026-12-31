import React from "react";
import { buildThumbUrl } from "../api/client";
import type { MediaDetailItem, SearchHit } from "../api/types";
import { useConfirmPulse } from "../ui/MotionPrimitives";
import { MediaViewerModal } from "./MediaViewerModal";

export interface SearchTabProps {
  query: string;
  yearFilter: string;
  typeFilter: string;
  personFilter: string;
  tagFilter: string;
  years: string[];
  peopleList: string[];
  topTags: string[];
  indexedCount: number;
  videosTranscribed: number;
  searching: boolean;
  results: SearchHit[];
  searchCount: number | null;
  searchError: boolean;
  activeDetail: MediaDetailItem | null;
  offline: boolean;
  onQueryChange: (val: string) => void;
  onYearChange: (val: string) => void;
  onTypeChange: (val: string) => void;
  onPersonChange: (val: string) => void;
  onTagChange: (val: string) => void;
  onSubmitSearch: () => void;
  onInspectItem: (relPath: string) => void;
  onCloseInspector: () => void;
  onOpenLocation: (relPath: string) => void;
  onSaveMetadata: (
    relPath: string,
    patch: { people: string[]; tags: string[]; summary: string; event_type: string }
  ) => Promise<void>;
}

/** Built-in media library, transcript player, and editable metadata explorer. */
export const SearchTab: React.FC<SearchTabProps> = ({
  query,
  yearFilter,
  typeFilter,
  personFilter,
  tagFilter,
  years,
  peopleList,
  topTags,
  indexedCount,
  videosTranscribed,
  searching,
  results,
  searchCount,
  searchError,
  activeDetail,
  offline,
  onQueryChange,
  onYearChange,
  onTypeChange,
  onPersonChange,
  onTagChange,
  onSubmitSearch,
  onInspectItem,
  onCloseInspector,
  onOpenLocation,
  onSaveMetadata,
}) => {
  const submitPulse = useConfirmPulse();

  let summaryText = `Search across captions, people, tags, OCR signs, and ${videosTranscribed} transcribed video(s). Click any item to play with captions or inspect/edit metadata.`;
  if (searching) {
    summaryText = "Searching...";
  } else if (searchError) {
    summaryText = "Search failed. Check that VaultPilot is still running.";
  } else if (searchCount !== null) {
    summaryText = `Found ${searchCount} matching item(s) out of ${indexedCount} indexed.`;
  }

  return (
    <div className="surface-panel">
      <h2>Built-In Media Library &amp; Video Transcript Viewer</h2>
      <p id="search-summary" className="hint">
        {summaryText}
      </p>
      <div className="search-bar">
        <input
          id="search.query_input"
          data-testid="search.query_input"
          className="input"
          type="search"
          placeholder="Search words spoken in videos, people, tags, objects, or OCR..."
          aria-label="Search archive query"
          value={query}
          onChange={(ev: React.ChangeEvent<HTMLInputElement>): void => onQueryChange(ev.target.value)}
          onKeyDown={(ev: React.KeyboardEvent<HTMLInputElement>): void => {
            if (ev.key === "Enter") {
              ev.preventDefault();
              onSubmitSearch();
            }
          }}
        />
        <select
          id="search.year_filter"
          data-testid="search.year_filter"
          className="input input-filter"
          aria-label="Filter by Year"
          value={yearFilter}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void => onYearChange(ev.target.value)}
        >
          <option value="">All Years</option>
          {years.map((yr) => (
            <option key={yr} value={yr}>
              {yr}
            </option>
          ))}
        </select>
        <select
          id="search.type_filter"
          data-testid="search.type_filter"
          className="input input-filter"
          aria-label="Filter by Media Type"
          value={typeFilter}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void => onTypeChange(ev.target.value)}
        >
          <option value="">Photos + Videos</option>
          <option value="image">Photos Only</option>
          <option value="video">Videos Only</option>
        </select>
        <select
          id="search.person_filter"
          data-testid="search.person_filter"
          className="input input-filter"
          aria-label="Filter by Person"
          value={personFilter}
          onChange={(ev: React.ChangeEvent<HTMLSelectElement>): void => onPersonChange(ev.target.value)}
        >
          <option value="">All People</option>
          {peopleList.map((person) => (
            <option key={person} value={person}>
              {person}
            </option>
          ))}
        </select>
        <button
          type="button"
          id="search.submit_btn"
          data-testid="search.submit_btn"
          data-pulse={submitPulse.pulseProps["data-pulse"]}
          className="btn btn-primary ui-pulse-confirm"
          onClick={(): void => {
            submitPulse.triggerPulse();
            onSubmitSearch();
          }}
        >
          Search
        </button>
      </div>

      {topTags.length > 0 && (
        <div className="tag-row">
          {topTags.slice(0, 16).map((tg) => (
            <button
              key={tg}
              type="button"
              data-testid="search.tag_filter_btn"
              className={`tag-filter-btn${tagFilter === tg ? " active" : ""}`}
              onClick={(): void => onTagChange(tagFilter === tg ? "" : tg)}
            >
              {tg}
            </button>
          ))}
        </div>
      )}

      <div id="search-results" className="search-results mt-12">
        {searchCount === null ? (
          <p className="empty-state">
            Click Search with an empty box to browse all indexed files, or filter by year, person, tag, or spoken video quotes.
          </p>
        ) : results.length === 0 ? (
          <p className="empty-state">
            {indexedCount === 0
              ? "Nothing is indexed yet. Run Autopilot or the Pipeline tab first."
              : `No results matching your current filters. Clear filters or try fewer words.`}
          </p>
        ) : (
          results.map((item) => {
            const dateStr = [item.year, item.month, item.day].filter(Boolean).join("-") || "unknown date";
            const tags = item.tags
              ? String(item.tags)
                  .split(",")
                  .map((tok) => tok.trim())
                  .filter(Boolean)
                  .slice(0, 8)
              : [];

            return (
              <div key={item.rel_path} className="search-result-panel">
                {item.media_type === "image" ? (
                  <img
                    className="result-thumb"
                    alt=""
                    loading="lazy"
                    src={buildThumbUrl(item.rel_path)}
                    onError={(ev: React.SyntheticEvent<HTMLImageElement>): void => {
                      ev.currentTarget.style.visibility = "hidden";
                    }}
                  />
                ) : (
                  <div className="result-thumb result-thumb-empty">
                    {item.transcript_snippet ? "Video (Captions)" : "Video"}
                  </div>
                )}

                <div>
                  <div className="result-head">
                    <strong>{item.rel_path}</strong>
                    <div className="btn-row">
                      <button
                        type="button"
                        data-testid="search.inspect_btn"
                        className="btn btn-primary btn-compact"
                        onClick={(): void => onInspectItem(item.rel_path)}
                      >
                        {item.media_type === "video" ? "Play & Transcript" : "Inspect Metadata"}
                      </button>
                      <button
                        type="button"
                        data-testid="search.open_folder_btn"
                        className="btn btn-secondary btn-compact"
                        onClick={(): void => onOpenLocation(item.rel_path)}
                      >
                        Open Folder
                      </button>
                    </div>
                  </div>
                  <div className="hint">{`${dateStr} | ${item.media_type || "media"} | People: ${item.people || "none"}`}</div>
                  <div>{item.summary || ""}</div>
                  {item.ocr_text && <div className="hint">{`OCR: ${item.ocr_text}`}</div>}
                  {item.transcript_snippet && <div className="hint">{`Speech: ${item.transcript_snippet}`}</div>}
                  {tags.length > 0 && (
                    <div className="tag-row">
                      {tags.map((tag) => (
                        <span key={tag} className="tag-chip">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>

      <MediaViewerModal
        item={activeDetail}
        offline={offline}
        onClose={onCloseInspector}
        onOpenLocation={onOpenLocation}
        onSaveMetadata={onSaveMetadata}
      />
    </div>
  );
};
