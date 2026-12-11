/**
 * Route-level loading placeholder shown while a lazy page chunk loads.
 * Shared by the router fallback (main.tsx) and the per-page Suspense
 * fallback (App.tsx) so both stay identical.
 */
export default function RouteSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading page">
      <div className="h-12 animate-pulse rounded-lg bg-bg-elev-2" />
      <div className="h-40 animate-pulse rounded-lg bg-bg-elev-2" />
      <div className="h-24 animate-pulse rounded-lg bg-bg-elev-2" />
    </div>
  );
}
