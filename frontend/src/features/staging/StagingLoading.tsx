/** Loading placeholder for the Staging page. */
import { Skeleton, SkeletonRows, Spinner } from "../../components/Skeleton";

export function StagingLoading() {
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Staging</h2>
        <p className="text-sm text-text-dim">
          Review and edit AI suggestions before committing to disk.
        </p>
      </div>
      <div className="flex items-center gap-2 px-1 text-sm text-text-dim">
        <Spinner size={16} label="Loading staged assets…" />
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
        <div className="ui-surface lg:col-span-3">
          <SkeletonRows rows={6} />
        </div>
        <div className="ui-surface">
          <Skeleton className="h-48" />
        </div>
      </div>
    </div>
  );
}
