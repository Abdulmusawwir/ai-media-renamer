import type { LiveResult } from "../../utils/analysisResults";

const MAX_RENDERED = 500;

interface ResultsGridProps {
  results: Record<string, LiveResult>;
  showAll: boolean;
  onShowAll: () => void;
}

/** Live result cards, capped for huge runs with an explicit expand control. */
export function ResultsGrid({ results, showAll, onShowAll }: ResultsGridProps) {
  const entries = Object.entries(results);
  if (entries.length === 0) return null;
  const shown = showAll ? entries : entries.slice(0, MAX_RENDERED);
  return (
    <>
      <div className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
        {shown.map(([path, result]) => (
          <div key={path} className="rounded-md border border-border bg-bg p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-[11px] text-text-dim" title={path}>
                {result.originalName}
              </span>
              <span className="shrink-0 rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-semibold text-accent">
                {result.category}
              </span>
            </div>
            <p
              className="mt-1 truncate text-sm font-medium text-text"
              title={result.stagedName || undefined}
            >
              {result.stagedName || "Analyzing..."}
            </p>
            {result.tags.length > 0 && (
              <p
                className="mt-1 truncate text-[11px] text-text-dim"
                title={result.tags.join(", ")}
              >
                {result.tags.join(", ")}
              </p>
            )}
            {result.summary && (
              <p className="mt-1 truncate text-[11px] text-text-dim" title={result.summary}>
                {result.summary}
              </p>
            )}
          </div>
        ))}
      </div>
      {!showAll && entries.length > MAX_RENDERED && (
        <button
          type="button"
          className="mb-3 text-xs text-accent hover:underline"
          onClick={onShowAll}
        >
          Show all {entries.length} result cards
        </button>
      )}
    </>
  );
}
