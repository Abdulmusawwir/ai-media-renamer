/** Pure helpers and constants for the Staging page. */
import type { FilterFn } from "@tanstack/react-table";

import type { StagedAsset } from "../../api/client";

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
export function assetKey(asset: StagedAsset): string {
  return asset.original_path || asset.asset_id || asset.original_name;
}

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
