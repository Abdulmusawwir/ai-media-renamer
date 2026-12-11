import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

export interface EmptyStateProps {
  icon?: LucideIcon;
  message: ReactNode;
  actionLabel?: ReactNode;
  onAction?: () => void;
  actionVariant?: "primary" | "secondary";
  actionDisabled?: boolean;
}

/**
 * Shared empty-state block (`.ui-empty`). Callers keep their own table cell or
 * section wrapper; this never emits table markup.
 */
export function EmptyState({
  icon: Icon,
  message,
  actionLabel,
  onAction,
  actionVariant = "primary",
  actionDisabled,
}: EmptyStateProps) {
  return (
    <div className="ui-empty">
      {Icon && (
        <span className="ui-empty-icon">
          <Icon size={18} />
        </span>
      )}
      {message}
      {actionLabel && onAction && (
        <button
          type="button"
          className={`ui-btn ui-btn-${actionVariant} ui-empty-action`}
          onClick={onAction}
          disabled={actionDisabled}
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}
