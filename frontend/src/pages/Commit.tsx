import { PageHeader } from "../components/PageHeader";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { GitCommit, Undo2, Download, ArrowLeft } from "lucide-react";
import { useStaging, useCommit, useRollback, downloadStagingCsv } from "../hooks/api";
import { useStore, useToast } from "../store";
import { middleTruncate } from "../utils/middleTruncate";
import ConfirmDialog from "../components/ConfirmDialog";
import DirectoryPicker from "../components/DirectoryPicker";
import { desktop, isDesktop } from "../desktop";
import { rowIdFor } from "../utils/stagingSelection";
import {
  getRollbackBatches,
  previewCommit,
  type CommitPreviewEntry,
  type CommitResponse,
  type RollbackBatchSummary,
  type StagedAsset,
} from "../api/client";

/** Commit/preview payloads do not need thumbnails - keep them off the wire. */
const stripThumbs = (rowsToSend: StagedAsset[]): StagedAsset[] =>
  rowsToSend.map(({ base64_data: _b, ...rest }) => rest) as StagedAsset[];

function expectedBasename(entry: CommitPreviewEntry, skipRename: boolean): string {
  if (skipRename) return entry.original_name;
  const dot = entry.original_path.lastIndexOf(".");
  const suffix = dot >= 0 ? entry.original_path.slice(dot).toLowerCase() : "";
  return `${entry.staged_name}${suffix}`;
}

export default function Commit() {
  const navigate = useNavigate();
  const toast = useToast();
  const query = useStaging();
  const commitMut = useCommit();
  const rollbackMut = useRollback();
  const settings = useStore((s) => s.analysisSettings);
  const stagingSelection = useStore((s) => s.stagingSelection);
  const setStagingSelection = useStore((s) => s.setStagingSelection);

  const rows = query.data?.assets ?? [];

  const [sortFolders, setSortFolders] = useState(settings.sort_folders);
  const [skipRename, setSkipRename] = useState(settings.skip_rename);
  const [skipMetadata, setSkipMetadata] = useState(settings.skip_metadata);
  useEffect(() => setSortFolders(settings.sort_folders), [settings.sort_folders]);
  useEffect(() => setSkipRename(settings.skip_rename), [settings.skip_rename]);
  useEffect(() => setSkipMetadata(settings.skip_metadata), [settings.skip_metadata]);

  const selectedIds = useMemo(
    () => Object.keys(stagingSelection).filter((k) => stagingSelection[k]),
    [stagingSelection],
  );
  const [scope, setScope] = useState<"selected" | "all">("selected");
  const [targetDir, setTargetDir] = useState<string | null>(null);
  const [showTargetPicker, setShowTargetPicker] = useState(false);
  const scopedRows = useMemo(() => {
    if (scope !== "selected") return rows;
    const selected = new Set(selectedIds);
    return rows.filter((row, index) => selected.has(rowIdFor(row, index)));
  }, [rows, selectedIds, scope]);

  const [dialogOpen, setDialogOpen] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelButtonRef = useRef<HTMLButtonElement>(null);
  const [preview, setPreview] = useState<CommitPreviewEntry[] | null>(null);
  const [previewCounts, setPreviewCounts] = useState<{
    ready: number;
    already_committed: number;
    missing_source: number;
    invalid: number;
    source_changed: number;
  } | null>(null);
  const [batches, setBatches] = useState<RollbackBatchSummary[]>([]);

  const loadBatches = () => {
    getRollbackBatches()
      .then((res) => setBatches(res.batches))
      .catch(() => {
        /* history simply stays hidden when unavailable */
      });
  };
  useEffect(loadBatches, []);
  const [previewError, setPreviewError] = useState("");
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewNonce, setPreviewNonce] = useState(0);

  const [pendingRollback, setPendingRollback] = useState<{
    batchId?: string;
    label: string;
  } | null>(null);
  const [summary, setSummary] = useState<CommitResponse | null>(null);
  const [summaryRows, setSummaryRows] = useState<StagedAsset[]>([]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialogOpen && dialog && !dialog.open) {
      dialog.showModal();
      cancelButtonRef.current?.focus();
    }
  }, [dialogOpen]);

  useEffect(() => {
    if (!dialogOpen) return;
    let cancelled = false;
    setPreviewLoading(true);
    setPreviewError("");
    previewCommit({
      assets: stripThumbs(scopedRows),
      ...(targetDir ? { target_dir: targetDir } : {}),
      sort_folders: sortFolders,
      skip_rename: skipRename,
    })
      .then((res) => {
        if (cancelled) return;
        setPreview(res.assets);
        setPreviewCounts(res.counts);
      })
      .catch((err) => {
        if (!cancelled) setPreviewError(String(err));
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dialogOpen, scopedRows, sortFolders, skipRename, targetDir, previewNonce]);

  const collisions = useMemo(() => {
    if (!preview) return [];
    return preview.filter((entry) => {
      if (!entry.destination || entry.status === "already_committed") return false;
      const expected = expectedBasename(entry, skipRename);
      const actual = entry.destination.split(/[\\/]/).pop() ?? "";
      return actual !== expected;
    });
  }, [preview, skipRename]);

  const previewBlocking =
    previewCounts !== null && (previewCounts.missing_source > 0 || previewCounts.invalid > 0);

  const openCommitDialog = () => {
    if (rows.length === 0) {
      toast.error("Nothing staged to commit.");
      return;
    }
    setScope(selectedIds.length > 0 ? "selected" : "all");
    setSummary(null);
    setDialogOpen(true);
  };

  const doCommit = async () => {
    const toCommit = scopedRows;
    if (toCommit.length === 0) {
      toast.error("No rows in the selected scope.");
      return;
    }
    try {
      const res = await commitMut.mutateAsync({
        assets: stripThumbs(toCommit),
        ...(targetDir ? { target_dir: targetDir } : {}),
        sort_folders: sortFolders,
        skip_rename: skipRename,
        skip_metadata: skipMetadata,
      });
      setSummary(res);
      setSummaryRows(toCommit);
      loadBatches();
      dialogRef.current?.close();
      setStagingSelection((prev) => {
        const next = { ...prev };
        toCommit.forEach((row, index) => {
          const result = res.assets[index];
          if (result && result.status !== "failed") {
            delete next[rowIdFor(row, index)];
          }
        });
        return next;
      });
      if (res.failed > 0) {
        toast.error(
          `Commit finished with ${res.failed} failure(s) - see the summary below.`,
        );
      } else if (res.moved_metadata_failed > 0) {
        toast.info(
          `Moved ${res.moved_metadata_failed} file(s) but writing their tags failed - see the summary below.`,
        );
      } else if (res.committed === 0 && res.already_committed > 0) {
        toast.info("Those files were already committed - nothing moved.");
      } else {
        toast.success(`Committed ${res.committed} asset(s).`);
      }
    } catch (err) {
      toast.error(String(err));
    }
  };

  const doRollback = async (batchId?: string) => {
    try {
      const res = await rollbackMut.mutateAsync(batchId);
      const restored = Number(res.restored ?? 0);
      const failed = Number(res.failed ?? 0);
      const errors = Array.isArray(res.errors) ? res.errors.map(String) : [];
      if (restored > 0) setSummary(null);
      loadBatches();
      if (!res.ok && restored === 0) {
        toast.error(`Rollback failed: ${errors[0] ?? "nothing to undo"}`);
      } else if (failed > 0) {
        toast.error(`Rolled back ${restored} file(s), ${failed} failed.${errors[0] ? ` ${errors[0]}` : ""}`);
      } else {
        toast.success(`Rolled back ${restored} file(s).`);
      }
    } catch (err) {
      toast.error(String(err));
    }
  };

  const exportSummary = () => {
    if (!summary) return;
    const esc = (v: string) => `"${v.replace(/"/g, '""')}"`;
    const lines = [
      "original_path,destination,status,error",
      ...summaryRows.map((row, i) => {
        const result = summary.assets[i];
        return [
          esc(row.original_path || row.original_name),
          esc(result?.new_path ?? ""),
          esc(result?.status ?? ""),
          esc(result?.error ?? ""),
        ].join(",");
      }),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "commit-summary.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportCsv = async () => {
    try {
      await downloadStagingCsv();
    } catch (err) {
      toast.error(`Export failed: ${String(err)}`);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        icon={GitCommit}
        title="Commit & Export"
        description="Persist staged assets to disk (rename + metadata) or roll back the last batch."
        action={
          <button className="ui-btn ui-btn-secondary" onClick={() => navigate("/staging")}>
            <ArrowLeft size={14} /> Back to Staging
          </button>
        }
      />

      {query.isError && (
        <div className="ui-inline-error flex flex-wrap items-center justify-between gap-2" role="alert">
          <span>Failed to load staging: {String(query.error)}</span>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            style={{ padding: "4px 10px" }}
            onClick={() => {
              void query.refetch();
            }}
          >
            Retry
          </button>
        </div>
      )}

      <div className="ui-surface">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <button
            className="ui-btn ui-btn-primary"
            onClick={openCommitDialog}
            disabled={commitMut.isPending || rows.length === 0}
          >
            <GitCommit size={16} />
            {commitMut.isPending ? "Working…" : "Commit"}
          </button>
          <button
            className="ui-btn ui-btn-danger"
            onClick={() => setPendingRollback({ label: "the most recent commit batch" })}
            disabled={rollbackMut.isPending}
          >
            <Undo2 size={16} /> Rollback last batch
          </button>
          <button
            className="ui-btn ui-btn-secondary"
            onClick={() => {
              void exportCsv();
            }}
            disabled={rows.length === 0}
          >
            <Download size={14} /> Export CSV
          </button>
        </div>
        <div className="flex flex-wrap gap-4 text-sm text-text-dim">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={sortFolders}
              onChange={(e) => setSortFolders(e.target.checked)}
            />
            Sort into category folders
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={skipRename}
              onChange={(e) => setSkipRename(e.target.checked)}
            />
            Skip rename (copy with original names)
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={skipMetadata}
              onChange={(e) => setSkipMetadata(e.target.checked)}
            />
            Skip metadata writing
          </label>
        </div>
      </div>

      {batches.length > 0 && (
        <div className="ui-surface">
          <h3 className="mb-2 text-sm font-medium">Undo history</h3>
          <ul className="space-y-1.5">
            {batches.map((b) => (
              <li key={b.batch_id} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="flex-1 text-text-dim">
                  {new Date(b.timestamp).toLocaleString()} · {b.count} file
                  {b.count === 1 ? "" : "s"}
                </span>
                <button
                  type="button"
                  className="ui-btn ui-btn-secondary"
                  style={{ padding: "4px 10px" }}
                  onClick={() =>
                    setPendingRollback({
                      batchId: b.batch_id,
                      label: `the batch from ${new Date(b.timestamp).toLocaleString()}`,
                    })
                  }
                >
                  <Undo2 size={13} /> Roll back
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="ui-scroll overflow-x-auto rounded-lg border border-border bg-bg-elev">
        <table className="ui-table w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-border">
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Original
              </th>
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Proposed
              </th>
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Category
              </th>
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Status
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={r.original_name + i} className="border-b border-border/60">
                <td className="max-w-[240px] px-3 py-1.5 text-text-dim">
                  <span className="block truncate" dir="auto" title={r.original_path || r.original_name}>
                    {middleTruncate(r.original_name)}
                  </span>
                </td>
                <td className="max-w-[240px] px-3 py-1.5">
                  <span className="block truncate" dir="auto" title={r.staged_name}>
                    {r.staged_name}
                  </span>
                </td>
                <td className="px-3 py-1.5">{r.category}</td>
                <td className="px-3 py-1.5">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      r.commit_status === "committed"
                        ? "bg-ok/15 text-ok"
                        : r.commit_status === "failed" || r.commit_status === "moved_metadata_failed"
                          ? "bg-danger/15 text-danger"
                          : "bg-warn/15 text-warn"
                    }`}
                  >
                    {r.commit_status === "moved_metadata_failed"
                      ? "moved, tags failed"
                      : (r.commit_status ?? "pending")}
                  </span>
                  {r.commit_error && (
                    <div className="mt-1 text-xs text-danger">{r.commit_error}</div>
                  )}
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={4}>
                  <div className="ui-empty">
                    <span className="ui-empty-icon"><GitCommit size={18} /></span>
                    <span>Nothing is staged for commit yet.</span>
                    <button className="ui-btn ui-btn-secondary ui-empty-action" onClick={() => navigate("/staging")}>
                      Back to Staging
                    </button>
                  </div>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {summary && (
        <div className="ui-surface" aria-live="polite">
          <h3 className="mb-1 text-sm font-medium">Commit summary</h3>
          <p className="mb-3 text-sm text-text-dim">
            Committed {summary.committed} · Moved but tags failed{" "}
            {summary.moved_metadata_failed} · Failed {summary.failed}
            {summary.already_committed > 0 &&
              ` · Already committed (skipped) ${summary.already_committed}`}
          </p>
          <div className="space-y-2">
            {summaryRows.map((row, i) => {
              const result = summary.assets[i];
              return (
                <div key={`${row.original_name}-${i}`} className="text-sm">
                  <span className="text-text-dim">{middleTruncate(row.original_name)}</span>
                  {result?.new_path && (
                    <span title={result.new_path}>
                      {" → "}
                      {middleTruncate(result.new_path.split(/[\\/]/).pop() ?? result.new_path)}
                    </span>
                  )}
                  {result && (
                    <span
                      className={`ml-2 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        result.status === "committed"
                          ? "bg-ok/15 text-ok"
                          : result.status === "already_committed"
                            ? "bg-warn/15 text-warn"
                            : "bg-danger/15 text-danger"
                      }`}
                    >
                      {result.status === "moved_metadata_failed"
                        ? "moved, tags failed"
                        : result.status.replace(/_/g, " ")}
                    </span>
                  )}
                  {result?.error && (
                    <div className="text-xs text-danger">{result.error}</div>
                  )}
                </div>
              );
            })}
          </div>
          <button
            className="ui-btn ui-btn-secondary mt-3"
            style={{ marginRight: 8 }}
            onClick={exportSummary}
          >
            <Download size={16} /> Export summary CSV
          </button>
          {summary.batch_id && (
            <button
              className="ui-btn ui-btn-danger mt-3"
              onClick={() =>
                setPendingRollback({
                  batchId: summary.batch_id ?? undefined,
                  label: "this commit batch",
                })
              }
              disabled={rollbackMut.isPending}
            >
              <Undo2 size={16} /> Undo this batch
            </button>
          )}
        </div>
      )}

      <dialog
        ref={dialogRef}
        onClose={() => setDialogOpen(false)}
        className="w-[min(560px,92vw)] rounded-lg border border-border bg-bg-elev p-5 text-text shadow-xl"
        aria-labelledby="commit-dialog-title"
      >
        <h2 id="commit-dialog-title" className="mb-3 text-base font-semibold">
          Commit {scopedRows.length} file{scopedRows.length === 1 ? "" : "s"}?
        </h2>
        <div className="mb-3 space-y-2 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="commit-scope"
              checked={scope === "selected"}
              disabled={selectedIds.length === 0}
              onChange={() => setScope("selected")}
            />
            Selected rows only ({selectedIds.length})
          </label>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="commit-scope"
              checked={scope === "all"}
              onChange={() => setScope("all")}
            />
            All staged rows ({rows.length})
          </label>
        </div>
        <div className="mb-3 space-y-2 text-sm">
          <div className="font-medium">Destination</div>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="commit-destination"
              checked={targetDir === null}
              onChange={() => setTargetDir(null)}
            />
            Their current folders (in place)
          </label>
          <label className="flex items-center gap-2">
            <input
              type="radio"
              name="commit-destination"
              checked={targetDir !== null}
              onChange={() => setShowTargetPicker(true)}
            />
            Chosen folder…
          </label>
          {targetDir && (
            <div className="flex items-center gap-2 pl-6">
              <span className="min-w-0 flex-1 truncate" dir="auto" title={targetDir}>
                {targetDir}
              </span>
              <button
                type="button"
                className="text-accent hover:underline"
                onClick={() => setTargetDir(null)}
              >
                Clear
              </button>
            </div>
          )}
          <button
            type="button"
            className="ui-btn ui-btn-secondary ml-6"
            style={{ padding: "4px 10px" }}
            onClick={async () => {
              if (isDesktop) {
                try {
                  const picked = await desktop.pickFolder();
                  if (picked) setTargetDir(picked);
                } catch (err) {
                  toast.error(`Could not open the folder picker: ${String(err)}`);
                }
              } else {
                setShowTargetPicker((v) => !v);
              }
            }}
          >
            Choose folder…
          </button>
          {showTargetPicker && !isDesktop && (
            <div className="max-h-64 overflow-auto pl-6">
              <DirectoryPicker
                onAddFile={() => {}}
                onPickFolder={(path) => {
                  setTargetDir(path);
                  setShowTargetPicker(false);
                }}
              />
            </div>
          )}
        </div>
        <p className="mb-3 text-sm text-text-dim">
          {targetDir
            ? `Files will move into ${targetDir}${sortFolders ? " (separate subfolder per category)" : ""}.`
            : sortFolders
              ? "Files will move into category subfolders under their current folders."
              : "Files will be renamed in place in their current folders."}
          {skipRename && " Skip rename is on: files are copied keeping their original names."}
          {skipMetadata && " Skip metadata is on: no tags will be written inside the files."}
        </p>
        {previewLoading && <p className="mb-3 text-sm text-text-dim">Checking destinations…</p>}
        {previewError && (
          <div className="mb-3 text-sm text-danger">
            Couldn’t check destinations: {previewError}{" "}
            <button
              className="text-accent hover:underline"
              onClick={() => setPreviewNonce((n) => n + 1)}
            >
              Retry
            </button>
          </div>
        )}
        {preview && previewCounts && !previewLoading && (
          <div className="mb-3 text-sm text-text-dim" aria-live="polite">
            Ready {previewCounts.ready} · Already committed{" "}
            {previewCounts.already_committed} · Missing source{" "}
            {previewCounts.missing_source} · Invalid {previewCounts.invalid}
            {previewCounts.source_changed > 0 &&
              ` · Changed since analysis ${previewCounts.source_changed}`}
            {collisions.length > 0 && (
              <div className="mt-2 text-warn">
                Some names are already taken and will get a numeric suffix:
                <ul className="ml-4 list-disc">
                  {collisions.slice(0, 5).map((entry) => (
                    <li key={entry.original_path}>
                      {middleTruncate(entry.destination ?? "")}
                    </li>
                  ))}
                </ul>
                {collisions.length > 5 && <span>+{collisions.length - 5} more</span>}
              </div>
            )}
            {previewCounts.source_changed > 0 && (
              <p className="mt-2 text-warn">
                {previewCounts.source_changed} source file
                {previewCounts.source_changed === 1 ? " has" : "s have"} changed since
                analysis - committing will rename the current version on disk.
              </p>
            )}
            {previewBlocking && (
              <p className="mt-2 text-danger">
                Fix the missing or invalid rows first - those files are listed in the
                summary after a commit attempt, or remove them in Staging.
              </p>
            )}
          </div>
        )}
        <div className="flex justify-end gap-2">
          <button
            ref={cancelButtonRef}
            type="button"
            className="ui-btn ui-btn-secondary"
            onClick={() => dialogRef.current?.close()}
          >
            Cancel
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-primary"
            disabled={
              previewLoading ||
              !preview ||
              !!previewError ||
              previewBlocking ||
              scopedRows.length === 0 ||
              commitMut.isPending
            }
            onClick={() => {
              void doCommit();
            }}
          >
            {commitMut.isPending ? "Working…" : `Commit ${scopedRows.length} file${scopedRows.length === 1 ? "" : "s"}`}
          </button>
        </div>
      </dialog>

      <ConfirmDialog
        open={pendingRollback !== null}
        title="Roll back files?"
        description={`Files from ${pendingRollback?.label} will move back to their original locations and written tags will be removed.`}
        confirmLabel="Roll back"
        danger
        onConfirm={() => {
          const batchId = pendingRollback?.batchId;
          setPendingRollback(null);
          void doRollback(batchId);
        }}
        onCancel={() => setPendingRollback(null)}
      />
    </div>
  );
}
