import type { ReactNode } from "react";
import { SmallButton } from "./SmallButton";

export interface InlineErrorProps {
  message: ReactNode;
  onRetry?: () => void;
  retryLabel?: string;
  busy?: boolean;
}

/** Shared inline error row: message plus an optional compact retry button. */
export function InlineError({ message, onRetry, retryLabel, busy }: InlineErrorProps) {
  return (
    <div className="ui-inline-error flex flex-wrap items-center justify-between gap-2" role="alert">
      <span>{message}</span>
      {onRetry && (
        <SmallButton type="button" onClick={onRetry} disabled={busy}>
          {retryLabel ?? "Retry"}
        </SmallButton>
      )}
    </div>
  );
}
