import { PageHeader } from "../components/PageHeader";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Save, Trash2, FolderOpen, RefreshCw } from "lucide-react";
import {
  useSessions,
  useSaveSession,
  useDeleteSession,
  useLoadSession,
  useStaging,
} from "../hooks/api";
import { useStore, useToast, type AnalysisSettings } from "../store";
import { SkeletonRows } from "../components/Skeleton";
import { relativeFromIso } from "../utils/relativeTime";
import { sessionKey } from "../utils/analysisResults";
import ConfirmDialog from "../components/ConfirmDialog";

function sessionId(s: { name?: string; path?: string }): string {
  return sessionKey(s);
}

export default function Sessions() {
  const toast = useToast();
  const navigate = useNavigate();
  const query = useSessions();
  const save = useSaveSession();
  const del = useDeleteSession();
  const load = useLoadSession();
  const [notice, setNotice] = useState<string | null>(null);
  const analysisSettings = useStore((s) => s.analysisSettings);
  const setAnalysisSettings = useStore((s) => s.setAnalysisSettings);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);
  const stagingQuery = useStaging();
  const stagedCount = stagingQuery.data?.assets.length ?? 0;

  const sessions = query.data?.sessions ?? [];

  if (query.isLoading) {
    return (
      <div className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold">Sessions</h2>
          <p className="text-sm text-text-dim">
            Save, restore, and delete staging sessions.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <SkeletonRows rows={1} className="!space-y-0" />
        </div>
        <div className="ui-scroll overflow-x-auto ui-surface">
          <SkeletonRows rows={5} />
        </div>
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="space-y-4">
        <PageHeader
          icon={FolderOpen}
          title="Sessions"
          description="Save, restore, and delete staging sessions."
        />
        <div className="ui-inline-error flex flex-wrap items-center justify-between gap-2" role="alert">
          <span>Failed to load sessions: {String(query.error)}</span>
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
      </div>
    );
  }

  const onSave = async () => {
    setNotice(null);
    try {
      let savedProfile = "";
      try {
        savedProfile = localStorage.getItem("amr:analysis-profile") ?? "";
      } catch {
        /* storage unavailable */
      }
      const res = await save.mutateAsync({
        ...analysisSettings,
        ...(savedProfile ? { profile: savedProfile } : {}),
      });
      setNotice(`Saved session: ${res.path}`);
      toast.success("Session saved.");
    } catch (err) {
      toast.error(String(err));
    }
  };

  const onLoad = async (id: string) => {
    setNotice(null);
    try {
      const res = await load.mutateAsync(id);
      // Restore saved analysis settings (whitelisted keys only).
      const savedSettings = (res as { settings?: Record<string, unknown> }).settings;
      if (savedSettings && typeof savedSettings === "object") {
        const allowed = ["case_style", "max_chars", "language", "sort_folders", "skip_rename", "skip_metadata"] as const;
        const patch: Partial<AnalysisSettings> = {};
        for (const key of allowed) {
          if (key in savedSettings) {
            (patch as Record<string, unknown>)[key] = savedSettings[key];
          }
        }
        if (Object.keys(patch).length) setAnalysisSettings(patch);
        if (typeof savedSettings.profile === "string" && savedSettings.profile) {
          try {
            localStorage.setItem("amr:analysis-profile", savedSettings.profile);
          } catch {
            /* ignore */
          }
        }
      }
      setNotice(`Loaded ${res.asset_count} asset${res.asset_count === 1 ? "" : "s"}. Opening staging…`);
      toast.success(`Session restored: ${res.asset_count} assets.`);
      navigate("/staging");
    } catch (err) {
      toast.error(`Could not restore that session. Try saving a fresh one. (${String(err)})`);
    }
  };

  const onDelete = async (id: string) => {
    try {
      await del.mutateAsync(id);
      toast.success("Session deleted.");
    } catch (err) {
      toast.error(`Could not delete that session. Refresh the list and try again. (${String(err)})`);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        icon={FolderOpen}
        title="Sessions"
        description="Save, restore, and delete staging sessions."
        action={
          <>
            <button
              className="ui-btn ui-btn-primary"
              onClick={onSave}
              disabled={save.isPending || stagedCount === 0}
              title={stagedCount === 0 ? "Stage assets first - there is nothing to save yet" : undefined}
            >
              <Save size={16} /> Save current session
            </button>
            <button className="ui-btn ui-btn-secondary" onClick={() => query.refetch()}>
              <RefreshCw size={14} /> Refresh
            </button>
          </>
        }
      />

      {notice && (
        <div className="rounded-md border border-accent/40 bg-accent/10 px-3 py-2 text-sm text-accent">
          {notice}
        </div>
      )}

      <div className="ui-scroll overflow-x-auto rounded-lg border border-border bg-bg-elev">
        <table className="ui-table w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-border">
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Session
              </th>
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Modified
              </th>
              <th className="px-3 py-2 text-right text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Actions
              </th>
            </tr>
          </thead>
          <tbody>
            {sessions.map((s) => {
              const id = sessionId(s);
              return (
                <tr key={id} className="border-b border-border/60">
                  <td className="max-w-[260px] px-3 py-1.5">
                    <span className="flex min-w-0 items-center gap-2">
                      <FolderOpen size={14} className="shrink-0 text-text-dim" />
                      <span className="truncate" title={id}>
                        {id}
                      </span>
                    </span>
                  </td>
                  <td className="px-3 py-1.5 text-text-dim">
                    {relativeFromIso(String(s.created ?? s.modified ?? "")) ||
                      String(s.created ?? s.modified ?? "")}
                  </td>
                  <td className="px-3 py-1.5">
                    <div className="flex justify-end gap-2">
                      <button
                        className="flex items-center gap-1 rounded-md border border-border bg-bg-elev-2 px-2.5 py-1 text-xs hover:bg-bg"
                        onClick={() => onLoad(id)}
                        disabled={load.isPending}
                        title={`Restore ${id} and open staging`}
                      >
                        Restore
                      </button>
                      <button
                        className="flex items-center gap-1 rounded-md border border-danger/40 bg-danger/10 px-2.5 py-1 text-xs text-danger hover:bg-danger/20"
                        onClick={() => setPendingDeleteId(id)}
                        disabled={del.isPending}
                        title={`Delete session ${id}`}
                      >
                        <Trash2 size={13} /> Delete
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
            {sessions.length === 0 && (
              <tr>
                <td
                  colSpan={3}
                >
                  <div className="ui-empty">
                    <span className="ui-empty-icon"><FolderOpen size={18} /></span>
                    {stagedCount > 0 ? (
                      <>
                        <span>No saved sessions yet. Save the current staging set to keep it.</span>
                        <button className="ui-btn ui-btn-primary ui-empty-action" onClick={onSave} disabled={save.isPending}>
                          <Save size={15} /> Save current session
                        </button>
                      </>
                    ) : (
                      <>
                        <span>No saved sessions yet, and nothing is staged right now.</span>
                        <button
                          className="ui-btn ui-btn-primary ui-empty-action"
                          onClick={() => navigate("/analysis")}
                        >
                          Run an analysis first
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <ConfirmDialog
        open={pendingDeleteId !== null}
        title="Delete session?"
        description={`Session ${pendingDeleteId} will be permanently deleted. This cannot be undone.`}
        confirmLabel="Delete session"
        danger
        onConfirm={() => {
          const id = pendingDeleteId;
          setPendingDeleteId(null);
          if (id) void onDelete(id);
        }}
        onCancel={() => setPendingDeleteId(null)}
      />
    </div>
  );
}
