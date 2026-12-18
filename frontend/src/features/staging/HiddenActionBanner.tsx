/** Confirmation banner for actions that would also hit filtered-out rows. */
import { SmallButton } from "../../ui/SmallButton";

import type { PendingHiddenAction } from "./helpers";

export function HiddenActionBanner({
  pending,
  selectedCount,
  hiddenCount,
  onConfirmAll,
  onConfirmVisible,
  onCancel,
}: {
  pending: PendingHiddenAction;
  selectedCount: number;
  hiddenCount: number;
  onConfirmAll: () => void;
  onConfirmVisible: () => void;
  onCancel: () => void;
}) {
  return (
    <div
      className="flex flex-wrap items-center gap-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-sm"
      role="alert"
    >
      <span>
        {pending.type === "delete"
          ? "Delete"
          : pending.type === "tagadd"
            ? `Add tag "${pending.tag}" to`
            : "Apply category to"}{" "}
        {selectedCount} selected rows, including {hiddenCount} hidden by the filter?
      </span>
      <button
        className="ui-btn ui-btn-danger"
        style={{ padding: "4px 10px" }}
        onClick={onConfirmAll}
      >
        {pending.type === "delete"
          ? "Delete all"
          : pending.type === "tagadd"
            ? "Add to all"
            : "Apply to all"}
      </button>
      <SmallButton onClick={onConfirmVisible}>Visible rows only</SmallButton>
      <SmallButton onClick={onCancel}>Cancel</SmallButton>
    </div>
  );
}
