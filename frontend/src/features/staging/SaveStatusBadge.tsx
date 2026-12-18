/** Autosave status text and retry controls for the Staging toolbar. */
import { SmallButton } from "../../ui/SmallButton";

import { formatSaveStatus, type SaveStatus } from "./helpers";

export function SaveStatusBadge({
  status,
  savedAt,
  dirty,
  showGoAnyway,
  onRetry,
  onGoAnyway,
}: {
  status: SaveStatus;
  savedAt: string;
  dirty: boolean;
  showGoAnyway: boolean;
  onRetry: () => void;
  onGoAnyway: () => void;
}) {
  return (
    <>
      <span className="text-xs text-text-dim" role="status">
        {formatSaveStatus(status, savedAt, dirty)}
      </span>
      {status === "failed" && (
        <>
          <SmallButton onClick={onRetry}>Retry save</SmallButton>
          {showGoAnyway && <SmallButton onClick={onGoAnyway}>Go anyway</SmallButton>}
        </>
      )}
    </>
  );
}
