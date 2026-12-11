/**
 * Shared table classes for the dense list pages (Sessions, Models, Commit).
 * These mirror today's markup exactly; reuse them instead of re-styling a
 * table by hand. Page-specific cells keep their own classes.
 */
export const TABLE_SHELL_CLASS =
  "ui-scroll overflow-x-auto rounded-lg border border-border bg-bg-elev";

export const TABLE_CLASS = "ui-table w-full border-collapse text-sm";

export const TABLE_HEAD_ROW_CLASS = "border-b border-border";

export const TABLE_HEAD_CLASS =
  "px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim";

export const TABLE_HEAD_RIGHT_CLASS =
  "px-3 py-2 text-right text-[11px] font-semibold uppercase tracking-wide text-text-dim";
