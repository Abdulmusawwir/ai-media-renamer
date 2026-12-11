import { motion } from "framer-motion";

export interface ProgressBarProps {
  /** Current progress, clamped to 0..max. */
  value: number;
  /** Upper bound; defaults to 100. */
  max?: number;
  /** Accessible name for the progressbar. */
  ariaLabel: string;
  /** Optional visible caption above the track. */
  label?: string;
}

/**
 * Shared progress track. The fill animates with `scaleX` from `origin-left`
 * (never `width`), matching the motion rules in DESIGN.md.
 */
export function ProgressBar({ value, max = 100, ariaLabel, label }: ProgressBarProps) {
  const bound = max > 0 ? max : 100;
  const clamped = Math.min(bound, Math.max(0, value));
  return (
    <>
      {label && <div className="mb-1 text-xs text-text-dim">{label}</div>}
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-bg-elev-2"
        role="progressbar"
        aria-label={ariaLabel}
        aria-valuemin={0}
        aria-valuemax={bound}
        aria-valuenow={Math.round(clamped)}
      >
        <motion.div
          className="h-full w-full origin-left bg-accent"
          initial={{ scaleX: 0 }}
          animate={{ scaleX: clamped / bound }}
          transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
        />
      </div>
    </>
  );
}
