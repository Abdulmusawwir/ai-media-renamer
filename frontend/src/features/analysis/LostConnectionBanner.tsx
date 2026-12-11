import { Spinner } from "../../components/Skeleton";
import { SmallButton } from "../../ui/SmallButton";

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
      <SmallButton type="button" onClick={onCheckAgain}>
        Check again
      </SmallButton>
      <SmallButton type="button" onClick={onRerun}>
        Re-run
      </SmallButton>
    </div>
  );
}
