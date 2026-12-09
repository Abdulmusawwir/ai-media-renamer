export type FileStatus = "queued" | "analysing" | "done" | "failed";

export interface LiveResult {
  originalName: string;
  stagedName: string;
  category: string;
  tags: string[];
  summary: string;
}

export interface AnalyzedAsset {
  original_path?: string;
  original_name?: string;
  staged_name?: string;
  category?: string;
  tags?: string[];
  summary?: string;
}

/** Last path segment, used to match error events (which carry a basename). */
export function basename(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

export function initialFileStatus(files: string[]): Record<string, FileStatus> {
  return Object.fromEntries(files.map((file) => [file, "queued" as const]));
}

/**
 * Keyed by original path so a duplicate or repeated event updates the same
 * card instead of adding another one. Returns the input when the event has no
 * usable path.
 */
export function mergeLiveResult(
  prev: Record<string, LiveResult>,
  asset: AnalyzedAsset | undefined
): Record<string, LiveResult> {
  const path = asset?.original_path;
  if (!asset || !path) return prev;
  return {
    ...prev,
    [path]: {
      originalName: asset.original_name ?? path,
      stagedName: asset.staged_name ?? "",
      category: asset.category ?? "uncategorized",
      tags: Array.isArray(asset.tags) ? asset.tags : [],
      summary: asset.summary ?? "",
    },
  };
}

export function markFileStatus(
  prev: Record<string, FileStatus>,
  name: string,
  status: FileStatus
): Record<string, FileStatus> {
  return { ...prev, [name]: status };
}

export function forgetFileStatus(
  prev: Record<string, FileStatus>,
  name: string
): Record<string, FileStatus> {
  if (!(name in prev)) return prev;
  const next = { ...prev };
  delete next[name];
  return next;
}

/** Estimated remaining analysis time from pace so far; null until measurable. */
export function estimateRemainingMs(
  processed: number,
  total: number,
  elapsedMs: number,
): number | null {
  if (processed <= 0 || total <= processed || elapsedMs <= 0) return null;
  return (elapsedMs / processed) * (total - processed);
}

/** Human ETA: "~45s left", "~3m left", "~1h 5m left"; null passes through. */
export function formatEta(remainingMs: number | null): string | null {
  if (remainingMs === null || !Number.isFinite(remainingMs)) return null;
  const totalSeconds = Math.max(1, Math.ceil(remainingMs / 1000));
  if (totalSeconds < 60) return `~${totalSeconds}s left`;
  const minutes = Math.floor(totalSeconds / 60);
  if (minutes < 60) return `~${minutes}m left`;
  const hours = Math.floor(minutes / 60);
  return `~${hours}h ${minutes % 60}m left`;
}

/** A session's identifier is its name, or the filename from its stored path. */
export function sessionKey(session: { name?: string; path?: string }): string {
  const name = session.name ? String(session.name) : "";
  if (name) return name;
  const path = session.path ? String(session.path) : "";
  return path ? basename(path) : "";
}
