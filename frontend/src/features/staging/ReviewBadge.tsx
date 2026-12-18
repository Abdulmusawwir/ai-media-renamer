/**
 * Small "Review" marker for a staging row with deterministic warnings.
 * Renders nothing when there is nothing to review, so rows without reasons
 * keep exactly the same layout. The reasons ride the native title tooltip.
 */
export function ReviewBadge({ reasons }: { reasons?: string[] }) {
  if (!reasons || reasons.length === 0) return null;
  const detail = reasons.join("\n");
  return (
    <span
      className="inline-flex shrink-0 items-center rounded-full border border-warn/30 bg-warn/10 px-1.5 py-0.5 text-[10px] font-semibold text-warn"
      title={detail}
      aria-label={`Needs review: ${reasons.join("; ")}`}
    >
      Review
    </span>
  );
}
