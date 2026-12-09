import { Spinner } from "../../components/Skeleton";

interface LostConnectionBannerProps {
  phase: "checking" | "unconfirmed" | null;
  onCheckAgain: () => void;
  onRerun: () => void;
}

/** Non-blocking banner while a dropped analysis socket is being recovered. */
export function LostConnectionBanner({
  phase,
  onCheckAgain,
  onRerun,
}: LostConnectionBannerProps) {
  if (phase === "checking") {
    return (
      <div
        className="flex items-center gap-2 rounded-lg border border-warn/40 bg-warn/10 px-4 py-2.5 text-sm text-warn"
        role="status"
      >
        <Spinner size={15} />
        Connection lost - checking whether analysis finished on this computer…
      </div>
    );
  }
  if (phase !== "unconfirmed") return null;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-warn/40 bg-warn/10 px-4 py-2.5 text-sm text-warn">
      <span>
        Still running on this computer, but we can’t follow it here. Check Staging
        in a minute, or re-run.
      </span>
      <button
        type="button"
        className="ui-btn ui-btn-secondary"
        style={{ padding: "4px 10px" }}
        onClick={onCheckAgain}
      >
        Check again
      </button>
      <button
        type="button"
        className="ui-btn ui-btn-secondary"
        style={{ padding: "4px 10px" }}
        onClick={onRerun}
      >
        Re-run
      </button>
    </div>
  );
}
