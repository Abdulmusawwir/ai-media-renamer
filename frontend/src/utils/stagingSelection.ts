import type { StagedAsset } from "../api/client";

/**
 * Stable row identity for staging selection (DESIGN.md rule 10): full path,
 * else the server-assigned asset_id, else a positional fallback. The
 * positional fallback only applies to legacy rows that carry neither a
 * path nor an id, where no better identity exists.
 */
export function rowIdFor(asset: StagedAsset, index: number): string {
  return asset.original_path || asset.asset_id || `${asset.original_name}#${index}`;
}

/** Server/bulk identity for a row (no positional fallback). */
export function assetKey(asset: StagedAsset): string {
  return asset.original_path || asset.asset_id || asset.original_name;
}

/**
 * Inclusive range of visible row ids between anchor and target, in visible
 * (sorted/filtered) order. Returns null when the anchor is not currently
 * visible - callers then treat shift-click as a plain click.
 */
export function rangeIdsBetween(
  visibleIds: string[],
  anchorId: string,
  targetId: string,
): string[] | null {
  const a = visibleIds.indexOf(anchorId);
  const b = visibleIds.indexOf(targetId);
  if (a < 0 || b < 0) return null;
  const [lo, hi] = a <= b ? [a, b] : [b, a];
  return visibleIds.slice(lo, hi + 1);
}

/** How many selected ids are not in the current visible set. */
export function hiddenSelectedCount(selectedIds: string[], visibleIds: string[]): number {
  const visible = new Set(visibleIds);
  return selectedIds.filter((id) => !visible.has(id)).length;
}
