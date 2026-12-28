/** Pure helpers and constants for the Analysis page. */

import { estimateRemainingMs } from "../../utils/analysisResults";

export const FALLBACK_PROFILES = ["general_broll", "cinematography", "motion_overlays"];

/** Middle value of a list (mean of the two middle values when even); 0 when empty. */
export function median(values: number[]): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1
    ? sorted[mid]
    : (sorted[mid - 1] + sorted[mid]) / 2;
}

/**
 * Remaining time from the median of the last few asset durations.
 *
 * The median ignores one slow asset (a huge video, a model hiccup) that would
 * otherwise inflate a plain average for the rest of the run. With fewer than
 * two samples there is no "recent" trend yet, so this falls back to the
 * existing average pace (elapsed / processed). Null when there is nothing
 * left to estimate or nothing to measure yet.
 */
export function estimateRemainingMsFromDurations(
  recentDurationsMs: number[],
  processed: number,
  total: number,
  elapsedMs: number,
): number | null {
  if (total <= processed) return null;
  const usable = recentDurationsMs.filter((ms) => Number.isFinite(ms) && ms > 0);
  if (usable.length >= 2) return median(usable) * (total - processed);
  return estimateRemainingMs(processed, total, elapsedMs);
}

export const ANALYSIS_STEPS = [
  { label: "Add media", statuses: [""] },
  { label: "Extract", statuses: ["starting", "extracting"] },
  { label: "Analyze", statuses: ["analyzing"] },
  { label: "Review & commit", statuses: ["complete"] },
];

export function stepIndexFor(status: string): number {
  // A failed or cancelled run has no truthful "current" step: the error came
  // from an unknown phase, so leave the strip neutral and let the log explain.
  if (status === "error" || status === "cancelled") return -1;
  const found = ANALYSIS_STEPS.findIndex((step) => step.statuses.includes(status));
  return found < 0 ? 0 : found;
}

export function profileOptions(config: Record<string, unknown> | null): {
  value: string;
  label: string;
}[] {
  const pp = (config?.prompt_profiles as
    | { profiles?: Record<string, { label?: string }> }
    | undefined)?.profiles;
  const keys = pp ? Object.keys(pp) : [];
  if (keys.length === 0) {
    return FALLBACK_PROFILES.map((p) => ({ value: p, label: p }));
  }
  return keys.map((k) => ({ value: k, label: pp?.[k]?.label ?? k }));
}

export function autoRouteEnabled(config: Record<string, unknown> | null): boolean {
  const pp = config?.prompt_profiles as { auto_route?: boolean } | undefined;
  return pp?.auto_route !== false;
}

/**
 * Elapsed time for the asset being analysed: "12 s" under a minute, "1:34"
 * above. Negative or unusable input reads as "0 s" so the badge never shows
 * junk when a timestamp is missing.
 */
export function formatElapsed(ms: number): string {
  if (!Number.isFinite(ms)) return "0 s";
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  if (totalSeconds < 60) return `${totalSeconds} s`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export type FileKind = "visual" | "audio" | "spreadsheet" | "document";

/** Classify a path using the SAME config extension lists the engine uses. */
export function classifyFile(
  path: string,
  config: Record<string, unknown> | null,
): FileKind {
  const m = path.toLowerCase().match(/(\.[a-z0-9]+)$/);
  const ext = m ? m[1] : "";
  const has = (key: string) =>
    ((config?.[key] as string[] | undefined) ?? [])
      .map((e) => String(e).toLowerCase())
      .includes(ext);
  if (has("video_extensions") || has("image_extensions")) return "visual";
  if (has("audio_extensions")) return "audio";
  if (ext === ".xlsx" || ext === ".csv") return "spreadsheet";
  return "document";
}

/**
 * Upfront warning for a queue containing recordings while the speech-to-text
 * (Whisper) size is one of the small ones. The small sizes handle English
 * well but other languages poorly, and the user currently learns that only
 * from a log line after the run - if at all. Shown BEFORE the run so the
 * choice (continue anyway, or switch size in Settings) is theirs; it never
 * blocks. An unknown/missing size resolves to "base", mirroring the engine,
 * which falls back to base for anything outside its allow-list.
 */
export function smallWhisperWarning(
  filePaths: string[],
  config: Record<string, unknown> | null,
): string | null {
  const known = ["tiny", "base", "small", "medium", "large-v3"];
  const raw = String(
    (config?.model as { whisper_model?: unknown } | undefined)?.whisper_model ?? "",
  )
    .toLowerCase()
    .trim();
  const size = known.includes(raw) ? raw : "base";
  if (size !== "tiny" && size !== "base") return null;
  const recordings = filePaths.filter((f) => classifyFile(f, config) === "audio").length;
  if (recordings === 0) return null;
  return (
    `These ${recordings} recording${recordings === 1 ? "" : "s"} will be transcribed with the small "${size}" speech model. ` +
    "English is handled well, but other languages (for example Urdu) may give less accurate names. " +
    "You can switch to Small or Medium in Settings for better results (slower, one-time download) - " +
    "or just run the analysis either way."
  );
}

/** Shown when the queue has images/videos but the active model is text-only. */
export const VISION_MODEL_REQUIRED =
  "The active model cannot read images - pick a Vision model in Models.";

/**
 * Whether a run with these files would send images to a model that cannot
 * read them. `activeVision` is the environment's `active_vision`: true/false
 * when known, null when it cannot be told (no model configured).
 */
export function visionBlockReason(
  needsVision: boolean,
  activeVision: boolean | null | undefined,
): string | null {
  if (!needsVision || activeVision !== false) return null;
  return VISION_MODEL_REQUIRED;
}

/** Longest raw reply kept in the progress log, in characters. */
export const RAW_REPLY_LOG_LIMIT = 160;

/**
 * A short "what this run will cost" line from the active model's speed hint.
 *
 * `speedHint` is the models endpoint's `fit.speed`, e.g.
 * "~2.5 min per asset (1-6.5 min)" or "~15 s per asset": the first number is
 * the measured mean and the parenthetical, when present, is the low-high
 * spread. Both are multiplied by the queued file count; nothing new is
 * estimated here. Null when there is nothing honest to show (no files, or an
 * unknown/empty hint).
 */
export function formatRunEstimate(
  fileCount: number,
  speedHint: string | null | undefined,
): string | null {
  if (!Number.isFinite(fileCount) || fileCount <= 0) return null;
  const hint = (speedHint ?? "").trim();
  const meanMatch = hint.match(/~?\s*([\d.]+)\s*(s|min)\b/i);
  if (!meanMatch) return null;
  const mean = Number(meanMatch[1]);
  if (!Number.isFinite(mean) || mean <= 0) return null;
  const meanUnit = meanMatch[2].toLowerCase() === "s" ? "s" : "min";

  const rangeMatch = hint.match(/\(\s*([\d.]+)\s*-\s*([\d.]+)\s*(s|min)\s*\)/i);
  const range =
    rangeMatch && Number(rangeMatch[1]) > 0 && Number(rangeMatch[2]) > 0
      ? {
          low: Number(rangeMatch[1]),
          high: Number(rangeMatch[2]),
          unit: rangeMatch[3].toLowerCase() === "s" ? "s" : "min",
        }
      : null;

  const files = `${fileCount} ${fileCount === 1 ? "file" : "files"}`;
  let rangeText = "";
  if (range) {
    const lowText = formatDuration(range.low * fileCount, range.unit);
    const highText = formatDuration(range.high * fileCount, range.unit);
    // Same unit on both ends reads better as "12-78 min" than "12 min-78 min".
    const lowShort = range.unit === meanUnit ? lowText.replace(/ (s|min)$/, "") : lowText;
    rangeText = ` (${lowShort}-${highText})`;
  }
  return `${files} - roughly ${formatDuration(mean * fileCount, meanUnit)}${rangeText} with this model`;
}

function formatDuration(value: number, unit: string): string {
  if (unit === "min") return `${Math.round(value * 10) / 10} min`;
  if (value < 90) return `${Math.round(value)} s`;
  return `${Math.round((value / 60) * 10) / 10} min`;
}

/**
 * One log line for the model's raw reply, or null when there is none.
 *
 * Review-worthy rows carry the raw reply so a bad name can be understood; it
 * is whitespace-collapsed and cut to a bounded length so the log stays
 * readable and never receives a multi-line dump.
 */
export function formatRawReplyLine(
  raw: unknown,
  limit: number = RAW_REPLY_LOG_LIMIT,
): string | null {
  if (typeof raw !== "string") return null;
  const text = raw.replace(/\s+/g, " ").trim();
  if (!text) return null;
  if (text.length <= limit) return `raw reply: ${text}`;
  return `raw reply: ${text.slice(0, limit).trimEnd()}...`;
}
