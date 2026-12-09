/** Pure helpers and constants for the Analysis page. */

export const FALLBACK_PROFILES = ["general_broll", "cinematography", "motion_overlays"];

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
