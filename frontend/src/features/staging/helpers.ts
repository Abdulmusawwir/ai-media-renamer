/** Pure helpers and constants for the Staging page. */
import type { FilterFn, RowSelectionState } from "@tanstack/react-table";

import type { StagedAsset } from "../../api/client";
import { rangeIdsBetween } from "../../utils/stagingSelection";

export const PIE_COLORS = [
  "#3b82f6",
  "#22c55e",
  "#f59e0b",
  "#ef4444",
  "#a855f7",
  "#14b8a6",
  "#ec4899",
  "#84cc16",
];

export const CELL_INPUT_CLASS =
  "w-full rounded border border-transparent bg-transparent px-1 py-0.5 text-sm hover:border-border focus:border-accent focus:bg-bg";

/**
 * Identity for selection/bulk/delete: the full original path when the asset
 * has one, so two files that share a basename in different folders are
 * distinct rows (DESIGN.md rule 10). Path-less CSV-imported rows carry a
 * server-assigned `asset_id` instead; the filename is only a last-resort
 * fallback for rows that have neither.
 */
/**
 * Row identity used by selection and bulk edits. Re-exported from the shared
 * module so the page and its helpers can never drift from the Commit page.
 */
export { assetKey } from "../../utils/stagingSelection";

/** Case-insensitive match across the most relevant text columns. */
export const globalFilterFn: FilterFn<StagedAsset> = (row, _columnId, value) => {
  const q = String(value).toLowerCase().trim();
  if (!q) return true;
  const a = row.original;
  const hay = [
    a.original_name,
    a.staged_name,
    a.category,
    (a.tags ?? []).join(" "),
    a.description ?? "",
  ]
    .join(" ")
    .toLowerCase();
  return hay.includes(q);
};

/** Autosave states the toolbar renders. */
export type SaveStatus = "idle" | "saving" | "unsaved" | "saved" | "failed";

/** What the hidden-by-filter confirmation banner is about to do. */
export type PendingHiddenAction =
  | { type: "delete" }
  | { type: "bulk"; category: string }
  | { type: "tagadd"; tag: string };

/**
 * Save payload: strip the client-only selection flag and base64 thumbnails.
 * The server merge-preserves thumbnails by stable identity, so autosaves stay
 * small even with hundreds of rows.
 */
export function cleanRowsForSave(source: StagedAsset[]): StagedAsset[] {
  return source.map(({ selected: _s, base64_data: _b, ...rest }) => rest) as StagedAsset[];
}

/** Category dropdown options: configured categories plus any already on rows. */
export function buildCategoryOptions(categories: string[], rows: StagedAsset[]): string[] {
  const set = new Set<string>(categories);
  rows.forEach((r) => r.category && set.add(r.category));
  return Array.from(set).sort();
}

export interface CategorySlice {
  name: string;
  value: number;
}

/** Filter-aware pie data: visible rows by category, top 8 plus "Other". */
export function categoryChartData(assets: Pick<StagedAsset, "category">[]): CategorySlice[] {
  const counts = new Map<string, number>();
  assets.forEach((r) => {
    const c = r.category || "uncategorized";
    counts.set(c, (counts.get(c) ?? 0) + 1);
  });
  const sorted = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  const top = sorted.slice(0, 8).map(([name, value]) => ({ name, value }));
  if (sorted.length > 8) {
    top.push({
      name: "Other",
      value: sorted.slice(8).reduce((sum, [, v]) => sum + v, 0),
    });
  }
  return top;
}

/** Toolbar save-status text (empty when there is nothing to say). */
export function formatSaveStatus(status: SaveStatus, savedAt: string, dirty: boolean): string {
  if (status === "saving") return "Saving…";
  if (status === "saved" && savedAt) return `Saved ${savedAt}`;
  if (status === "failed") return "Save failed";
  return dirty ? "Unsaved changes" : "";
}

/** The category a bulk apply will use (a typed new one wins). */
export function effectiveBulkCategory(newCategory: string, category: string): string {
  return newCategory.trim() || category;
}

/** Category names become folder names at commit time, so reject path characters. */
export function isValidCategoryName(name: string): boolean {
  return !/[/\\:*?"<>|]/.test(name);
}

/** Bulk tag input → trimmed tag, tolerating a leading comma. */
export function normalizeTagInput(input: string): string {
  return input.trim().replace(/^,+\s*/, "");
}

export interface RowClickModifiers {
  shift: boolean;
  meta: boolean;
}

/**
 * Selection after a row click: Shift extends from the last clicked anchor over
 * the visible order (falling back to a plain click when the anchor was filtered
 * out), Meta toggles one row, and a plain click selects only that row while
 * keeping the other keys (as false) so hidden selections stay addressable.
 */
export function nextRowSelection(
  prev: RowSelectionState,
  clickedId: string,
  visibleIds: string[],
  anchorId: string | null,
  { shift, meta }: RowClickModifiers,
): RowSelectionState {
  const next: RowSelectionState = { ...prev };
  if (shift && anchorId !== null) {
    const range = rangeIdsBetween(visibleIds, anchorId, clickedId);
    if (range) {
      range.forEach((id) => {
        next[id] = true;
      });
      return next;
    }
  }
  if (meta) {
    next[clickedId] = !prev[clickedId];
  } else {
    Object.keys(next).forEach((k) => {
      next[k] = false;
    });
    next[clickedId] = true;
  }
  return next;
}
