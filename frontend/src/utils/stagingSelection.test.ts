import { describe, expect, it } from "vitest";

import type { StagedAsset } from "../api/client";
import { hiddenSelectedCount, rangeIdsBetween, rowIdFor } from "./stagingSelection";

const asset = (partial: Partial<StagedAsset>): StagedAsset =>
  ({
    original_path: "",
    original_name: "f.mp4",
    staged_name: "",
    category: "",
    tags: [],
    ...partial,
  }) as StagedAsset;

describe("rowIdFor", () => {
  it("prefers full path over asset_id and name", () => {
    expect(
      rowIdFor(asset({ original_path: "D:\\a\\f.mp4", asset_id: "csv-1", original_name: "f.mp4" }), 3),
    ).toBe("D:\\a\\f.mp4");
  });

  it("falls back to asset_id for path-less rows", () => {
    expect(rowIdFor(asset({ asset_id: "csv-9", original_name: "f.mp4" }), 0)).toBe("csv-9");
  });

  it("keeps duplicate basenames distinct by path and by fallback index", () => {
    const a = asset({ original_path: "D:\\a\\clip.mp4", original_name: "clip.mp4" });
    const b = asset({ original_path: "D:\\b\\clip.mp4", original_name: "clip.mp4" });
    expect(rowIdFor(a, 0)).not.toBe(rowIdFor(b, 1));
    const legacy = asset({ original_name: "clip.mp4" });
    expect(rowIdFor(legacy, 2)).not.toBe(rowIdFor(legacy, 5));
  });
});

describe("rangeIdsBetween (visible order, not index order)", () => {
  const visible = ["r0", "r3", "r6", "r9"]; // sorted/filtered view of originals 0,3,6,9

  it("selects exactly the visible slice between anchor and target", () => {
    expect(rangeIdsBetween(visible, "r0", "r6")).toEqual(["r0", "r3", "r6"]);
    expect(rangeIdsBetween(visible, "r9", "r3")).toEqual(["r3", "r6", "r9"]);
  });

  it("returns null when the anchor is filtered out", () => {
    expect(rangeIdsBetween(visible, "r1", "r3")).toBeNull();
  });
});

describe("hiddenSelectedCount", () => {
  it("counts selected rows hidden by the current filter", () => {
    expect(hiddenSelectedCount(["a", "b", "c"], ["a"])).toBe(2);
    expect(hiddenSelectedCount(["a"], ["a", "b"])).toBe(0);
  });
});
