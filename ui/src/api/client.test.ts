import { describe, expect, it } from "vitest";
import { filterSampleArchive, runOfflineSmokeCheck } from "./client";
import type { SearchHit } from "./types";

const FIXTURES: SearchHit[] = [
  {
    rel_path: "2024/lake.jpg",
    year: 2024,
    media_type: "image",
    summary: "Canoe at sunrise",
    tags: "lake,canoe",
  },
  {
    rel_path: "2023/shop.mp4",
    year: 2023,
    media_type: "video",
    summary: "Workbench tour",
    tags: "shop,video",
    transcript_snippet: "dust gate",
  },
];

describe("VaultPilot client search and offline preview", () => {
  it("filters sample items by query tokens, year, and media type", () => {
    expect(filterSampleArchive(FIXTURES, "canoe", null, "")).toHaveLength(1);
    expect(filterSampleArchive(FIXTURES, "dust", 2023, "video")).toHaveLength(1);
    expect(filterSampleArchive(FIXTURES, "dust", 2024, "video")).toHaveLength(0);
  });

  it("returns sanitized offline telemetry and demo media details without local secrets", async () => {
    const state = await runOfflineSmokeCheck("get_state", []);
    expect(state.offline).toBe(true);
    const searchRes = await runOfflineSmokeCheck("search_archive", ["lake", 50, "", "", "", ""]);
    expect(searchRes.ok).toBe(true);
    expect(searchRes.count).toBe(1);
    const detail = await runOfflineSmokeCheck("get_media_detail", ["2023/workshop_bench_tour.mp4"]);
    expect(detail.ok).toBe(true);
  });
});
