import { describe, expect, it } from "vitest";

import type { StagedAsset } from "../../api/client";
import {
  assetKey,
  buildCategoryOptions,
  categoryChartData,
  cleanRowsForSave,
  effectiveBulkCategory,
  formatSaveStatus,
  isValidCategoryName,
  nextRowSelection,
  normalizeTagInput,
} from "./helpers";

function asset(patch: Partial<StagedAsset> = {}): StagedAsset {
  return {
    original_path: "",
    original_name: "clip.mp4",
    staged_name: "clip.mp4",
    category: "",
    tags: [],
    ...patch,
  };
}

describe("assetKey", () => {
  it("prefers the full path over id and name", () => {
    expect(
      assetKey(asset({ original_path: "D:/a/clip.mp4", asset_id: "id1" })),
    ).toBe("D:/a/clip.mp4");
  });

  it("keeps same-basename files in different folders distinct", () => {
    const a = asset({ original_path: "D:/one/clip.mp4" });
    const b = asset({ original_path: "D:/two/clip.mp4" });
    expect(assetKey(a)).not.toBe(assetKey(b));
  });

  it("falls back to asset_id, then the filename", () => {
    expect(assetKey(asset({ asset_id: "id1" }))).toBe("id1");
    expect(assetKey(asset())).toBe("clip.mp4");
  });
});

describe("cleanRowsForSave", () => {
  it("drops the selection flag and base64 thumbnails only", () => {
    const source = [
      asset({
        selected: true,
        base64_data: "data:image/png;base64,x",
        category: "cat",
      }),
    ];
    expect(cleanRowsForSave(source)).toEqual([
      {
        original_path: "",
        original_name: "clip.mp4",
        staged_name: "clip.mp4",
        category: "cat",
        tags: [],
      },
    ]);
  });

  it("does not mutate the input rows", () => {
    const row = asset({ selected: true, base64_data: "data:image/png;base64,x" });
    cleanRowsForSave([row]);
    expect(row.selected).toBe(true);
    expect(row.base64_data).toBe("data:image/png;base64,x");
  });
});

describe("buildCategoryOptions", () => {
  it("unions configured and in-use categories, sorted and unique", () => {
    const rows = [
      asset({ category: "b" }),
      asset({ category: "a" }),
      asset({ category: "" }),
    ];
    expect(buildCategoryOptions(["b", "c"], rows)).toEqual(["a", "b", "c"]);
  });
});

describe("categoryChartData", () => {
  it("counts categories, groups empty ones and sorts by count", () => {
    const rows = [
      asset({ category: "a" }),
      asset({ category: "a" }),
      asset({ category: "b" }),
      asset({ category: "" }),
    ];
    expect(categoryChartData(rows)).toEqual([
      { name: "a", value: 2 },
      { name: "b", value: 1 },
      { name: "uncategorized", value: 1 },
    ]);
  });

  it("keeps the top 8 and folds the rest into Other", () => {
    const rows = Array.from({ length: 10 }, (_, i) =>
      asset({ category: `c${i}` }),
    );
    const data = categoryChartData(rows);
    expect(data).toHaveLength(9);
    expect(data.slice(0, 8).map((d) => d.name)).toEqual([
      "c0",
      "c1",
      "c2",
      "c3",
      "c4",
      "c5",
      "c6",
      "c7",
    ]);
    expect(data[8]).toEqual({ name: "Other", value: 2 });
  });
});

describe("formatSaveStatus", () => {
  it("prioritises live states over the dirty flag", () => {
    expect(formatSaveStatus("saving", "", true)).toBe("Saving…");
    expect(formatSaveStatus("failed", "", true)).toBe("Save failed");
    expect(formatSaveStatus("saved", "10:00", false)).toBe("Saved 10:00");
  });

  it("falls back to the dirty flag only when idle", () => {
    expect(formatSaveStatus("idle", "", true)).toBe("Unsaved changes");
    expect(formatSaveStatus("idle", "", false)).toBe("");
    expect(formatSaveStatus("unsaved", "", false)).toBe("");
    expect(formatSaveStatus("saved", "", false)).toBe("");
  });
});

describe("effectiveBulkCategory", () => {
  it("prefers a trimmed typed category and falls back to the picker", () => {
    expect(effectiveBulkCategory(" new ", "old")).toBe("new");
    expect(effectiveBulkCategory("   ", "old")).toBe("old");
    expect(effectiveBulkCategory("", "")).toBe("");
  });
});

describe("isValidCategoryName", () => {
  it("rejects path separators and Windows-reserved characters", () => {
    for (const ch of ["/", "\\", ":", "*", "?", '"', "<", ">", "|"]) {
      expect(isValidCategoryName(`a${ch}b`)).toBe(false);
    }
  });

  it("accepts ordinary names", () => {
    expect(isValidCategoryName("B-roll")).toBe(true);
    expect(isValidCategoryName("Cinematography")).toBe(true);
    expect(isValidCategoryName("")).toBe(true);
  });
});

describe("normalizeTagInput", () => {
  it("trims and tolerates leading commas", () => {
    expect(normalizeTagInput("  ,, sunset ")).toBe("sunset");
    expect(normalizeTagInput("sunset")).toBe("sunset");
    expect(normalizeTagInput("   ")).toBe("");
  });
});

describe("nextRowSelection", () => {
  const visible = ["a", "b", "c", "d"];

  it("plain click selects one row and keeps other keys as false", () => {
    const next = nextRowSelection({ a: true, d: true }, "b", visible, "a", {
      shift: false,
      meta: false,
    });
    expect(next).toEqual({ a: false, d: false, b: true });
    expect(Object.keys(next).sort()).toEqual(["a", "b", "d"]);
  });

  it("meta click toggles only the clicked row", () => {
    expect(
      nextRowSelection({ a: true }, "b", visible, "a", {
        shift: false,
        meta: true,
      }),
    ).toEqual({ a: true, b: true });
    expect(
      nextRowSelection({ a: true, b: true }, "a", visible, "b", {
        shift: false,
        meta: true,
      }),
    ).toEqual({ a: false, b: true });
  });

  it("shift click extends the range in visible order without clearing others", () => {
    expect(
      nextRowSelection({ z: true }, "c", visible, "a", {
        shift: true,
        meta: false,
      }),
    ).toEqual({ z: true, a: true, b: true, c: true });
    expect(
      nextRowSelection({}, "a", visible, "c", {
        shift: true,
        meta: false,
      }),
    ).toEqual({ a: true, b: true, c: true });
  });

  it("falls back to a plain click when the anchor is filtered out", () => {
    expect(
      nextRowSelection({ a: true }, "c", visible, "gone", {
        shift: true,
        meta: false,
      }),
    ).toEqual({ a: false, c: true });
  });
});
