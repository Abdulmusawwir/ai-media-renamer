import { describe, expect, it } from "vitest";

import {
  VISION_MODEL_REQUIRED,
  estimateRemainingMsFromDurations,
  formatRawReplyLine,
  formatRunEstimate,
  median,
  smallWhisperWarning,
  visionBlockReason,
} from "./helpers";

describe("median", () => {
  it("takes the middle value for an odd count", () => {
    expect(median([30, 10, 20])).toBe(20);
  });

  it("averages the two middle values for an even count", () => {
    expect(median([10, 20, 30, 40])).toBe(25);
  });

  it("returns 0 for an empty list", () => {
    expect(median([])).toBe(0);
  });
});

describe("estimateRemainingMsFromDurations", () => {
  it("multiplies the median recent duration by the remaining files", () => {
    // Median of [10s, 10s, 100s] is 10s; two files left -> 20s.
    expect(estimateRemainingMsFromDurations([10000, 10000, 100000], 3, 5, 60000)).toBe(20000);
  });

  it("resists an outlier: one slow asset does not blow up the ETA", () => {
    const steady = estimateRemainingMsFromDurations([10000, 10000, 10000, 10000], 4, 10, 40000);
    const withOutlier = estimateRemainingMsFromDurations(
      [10000, 10000, 10000, 600000],
      4,
      10,
      40000,
    );
    expect(steady).toBe(60000);
    expect(withOutlier).toBe(60000);
  });

  it("falls back to the average pace with 0-1 samples", () => {
    // No samples: average = 20s elapsed / 2 done -> 20s each, 2 left -> 40s.
    expect(estimateRemainingMsFromDurations([], 2, 4, 40000)).toBe(40000);
    // One sample is not a trend: still the average, not that asset's time.
    expect(estimateRemainingMsFromDurations([5000], 2, 4, 40000)).toBe(40000);
  });

  it("returns null when nothing remains or nothing is measurable", () => {
    expect(estimateRemainingMsFromDurations([10000, 10000], 4, 4, 40000)).toBeNull();
    expect(estimateRemainingMsFromDurations([], 0, 4, 0)).toBeNull();
    // An all-unusable sample list degrades to the average fallback.
    expect(estimateRemainingMsFromDurations([0, Number.NaN], 0, 4, 1000)).toBeNull();
  });
});

describe("formatRawReplyLine", () => {
  it("keeps a short reply on one line", () => {
    expect(formatRawReplyLine('  {"ok": true}\n')).toBe('raw reply: {"ok": true}');
  });

  it("truncates a long reply with an ellipsis marker", () => {
    const line = formatRawReplyLine("x".repeat(500));
    expect(line).toBe(`raw reply: ${"x".repeat(160)}...`);
  });

  it("returns null for empty or missing replies", () => {
    expect(formatRawReplyLine("")).toBeNull();
    expect(formatRawReplyLine("   \n ")).toBeNull();
    expect(formatRawReplyLine(undefined)).toBeNull();
    expect(formatRawReplyLine(null)).toBeNull();
  });
});

describe("formatRunEstimate", () => {
  it("multiplies the mean and the low-high spread by the file count", () => {
    expect(formatRunEstimate(12, "~2.5 min per asset (1-6.5 min)")).toBe(
      "12 files - roughly 30 min (12-78 min) with this model",
    );
  });

  it("keeps seconds for a short run and switches to minutes past 90 s", () => {
    expect(formatRunEstimate(4, "~15 s per asset")).toBe(
      "4 files - roughly 60 s with this model",
    );
    expect(formatRunEstimate(10, "~15 s per asset")).toBe(
      "10 files - roughly 2.5 min with this model",
    );
  });

  it("uses the singular for one file", () => {
    expect(formatRunEstimate(1, "~2 min per asset")).toBe(
      "1 file - roughly 2 min with this model",
    );
  });

  it("hides an unknown or empty hint", () => {
    expect(formatRunEstimate(5, "")).toBeNull();
    expect(formatRunEstimate(5, undefined)).toBeNull();
    expect(formatRunEstimate(5, "estimated per asset")).toBeNull();
  });

  it("hides the line when nothing is queued", () => {
    expect(formatRunEstimate(0, "~2.5 min per asset (1-6.5 min)")).toBeNull();
  });
});

describe("smallWhisperWarning", () => {
  const audioConfig = (whisper_model?: string) => ({
    audio_extensions: [".mp3", ".opus"],
    video_extensions: [".mp4"],
    image_extensions: [".jpg"],
    model: whisper_model === undefined ? {} : { whisper_model },
  });

  it("warns before a run when recordings are queued with the base model", () => {
    const warning = smallWhisperWarning(["C:\\notes\\a.opus"], audioConfig("base"));
    expect(warning).toContain('"base"');
    expect(warning).toContain("1 recording");
    expect(warning).toContain("Settings");
  });

  it("defaults an unset or unknown size to base, like the engine", () => {
    expect(smallWhisperWarning(["a.mp3"], audioConfig())).toContain('"base"');
    expect(smallWhisperWarning(["a.mp3"], audioConfig("C:/evil"))).toContain('"base"');
  });

  it("stays quiet once a larger size is chosen", () => {
    expect(smallWhisperWarning(["a.mp3"], audioConfig("small"))).toBeNull();
    expect(smallWhisperWarning(["a.mp3"], audioConfig("medium"))).toBeNull();
  });

  it("stays quiet when no recordings are queued", () => {
    expect(smallWhisperWarning(["clip.mp4", "photo.jpg"], audioConfig("base"))).toBeNull();
    expect(smallWhisperWarning([], audioConfig("base"))).toBeNull();
  });
});

describe("visionBlockReason", () => {
  it("blocks visual files when the active model is known text-only", () => {
    expect(visionBlockReason(true, false)).toBe(VISION_MODEL_REQUIRED);
  });

  it("does not block when the active model reads images", () => {
    expect(visionBlockReason(true, true)).toBeNull();
  });

  it("does not guess when the active model is unknown", () => {
    expect(visionBlockReason(true, null)).toBeNull();
    expect(visionBlockReason(true, undefined)).toBeNull();
  });

  it("does not block a text-only queue", () => {
    expect(visionBlockReason(false, false)).toBeNull();
  });
});
