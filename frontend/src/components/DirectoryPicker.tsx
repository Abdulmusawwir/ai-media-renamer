import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronRight,
  File,
  FileAudio,
  FileImage,
  FileText,
  FileVideo,
  Folder,
  FolderOpen,
  Plus,
  Clock,
} from "lucide-react";
import { authHeaders, browseFolder, type BrowseEntry, type BrowseResponse } from "../api/client";
import { relativeTime } from "../utils/relativeTime";
import { middleTruncate } from "../utils/middleTruncate";
import { useToast } from "../store";
import { Tooltip } from "./Tooltip";

const RECENTS_KEY = "amr:recent-dirs";
const MAX_RECENTS = 8;
/** Rendering cap per list (DESIGN.md rule 11): a 10,000-entry folder must
 *  not put 10,000 buttons in the DOM. "Show all" expands on demand. */
const ENTRY_RENDER_CAP = 500;
/** Server-side first-page cap (see /api/browse limit/q): beyond this the
 *  API reports `truncated` and the name filter searches server-side. */
const BROWSE_LIMIT = 2000;

export interface RecentDir {
  path: string;
  at: number;
}

/** Stored paths are client-controlled; only plausible absolute paths are used. */
function isPlausiblePath(value: unknown): value is string {
  if (typeof value !== "string" || !value.trim()) return false;
  return /^[A-Za-z]:[\\/]/.test(value) || value.startsWith("\\") || value.startsWith("/");
}

/** Record a recently-used folder (shared by the picker and Analysis add paths). */
export function recordRecentDir(dir: string): RecentDir[] {
  if (!isPlausiblePath(dir)) return readRecentDirs();
  const next = [
    { path: dir, at: Date.now() },
    ...readRecentDirs().filter((entry) => entry.path !== dir),
  ].slice(0, MAX_RECENTS);
  try {
    localStorage.setItem(RECENTS_KEY, JSON.stringify(next));
  } catch {
    /* ignore persistence failures */
  }
  return next;
}

export function readRecentDirs(): RecentDir[] {
  try {
    const raw = localStorage.getItem(RECENTS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .map((entry) =>
        typeof entry === "string"
          ? { path: entry, at: 0 }
          : { path: entry?.path, at: entry?.at }
      )
      .filter(
        (entry): entry is RecentDir =>
          isPlausiblePath(entry.path) && typeof entry.at === "number"
      )
      .slice(0, MAX_RECENTS);
  } catch {
    return [];
  }
}

interface DirectoryPickerProps {
  onAddFile: (entry: BrowseEntry) => void;
  onAddFiles?: (entries: BrowseEntry[]) => void;
  /** When set, folder rows pick that folder instead of navigating into it. */
  onPickFolder?: (path: string) => void;
}

export default function DirectoryPicker({ onAddFile, onAddFiles, onPickFolder }: DirectoryPickerProps) {
  const [browse, setBrowse] = useState<BrowseResponse | null>(null);
  const [path, setPath] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [recents, setRecents] = useState<RecentDir[]>(() => readRecentDirs());
  const [filter, setFilter] = useState("");
  const [showAllEntries, setShowAllEntries] = useState(false);
  const [entryOffset, setEntryOffset] = useState(0);
  const [serverQ, setServerQ] = useState("");
  const [serverRecursive, setServerRecursive] = useState(false);
  const [recursiveSearch, setRecursiveSearch] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const toast = useToast();

  const pushRecent = useCallback((dir: string) => {
    setRecents(recordRecentDir(dir));
  }, []);

  const searchTimer = useRef<number | null>(null);

  const doBrowse = useCallback(
    async (target?: string, opts?: { q?: string; keepFilter?: boolean; recursive?: boolean }) => {
      setBusy(true);
      try {
        const res = await browseFolder(target, {
          limit: BROWSE_LIMIT,
          ...(opts?.q ? { q: opts.q } : {}),
          ...(opts?.recursive ? { recursive: true } : {}),
        });
        setBrowse(res);
        setPath(res.path);
        setEntryOffset(0);
        setServerQ(opts?.q ?? "");
        setServerRecursive(Boolean(opts?.recursive));
        if (!opts?.keepFilter) setFilter("");
        setShowAllEntries(false);
        // Record user-initiated navigations (skip the initial empty load).
        if (target) pushRecent(res.path);
      } catch (err) {
        const msg = String(err);
        // Probe a different endpoint to tell whether the *whole* backend is
        // unreachable (VPN/proxy/antivirus intercepting localhost) vs. a
        // browse-specific issue. Surfaces as part of the toast.
        let diag = "";
        try {
          const probe = await fetch("/api/environment", {
            method: "GET",
            headers: authHeaders(),
          });
          diag = probe.ok
            ? " (but /api/environment IS reachable)"
            : ` (and /api/environment -> ${probe.status})`;
        } catch {
          diag = " (and /api/environment is ALSO unreachable)";
        }
        const origin = window.location.origin;
        const network = /network|Failed to fetch|ERR_/i.test(msg);
        if (network) {
          toast.error(
            `Can't reach backend at ${origin}${diag}. If you use a VPN, proxy, ` +
              `or antivirus with web shielding, it is likely intercepting localhost — ` +
              `add 127.0.0.1 to its bypass list. [${msg}]`
          );
        } else {
          toast.error(`Browse failed: ${msg}${diag}`);
        }
      } finally {
        setBusy(false);
      }
    },
    [toast, pushRecent]
  );

  // When the server truncated the listing, the client-side filter can only
  // see the first page — after a short debounce, search the whole folder
  // server-side instead (keeping the typed filter text intact).
  const onFilterInput = (value: string) => {
    setFilter(value);
    if (!browse?.truncated) return;
    if (searchTimer.current !== null) window.clearTimeout(searchTimer.current);
    const q = value.trim();
    searchTimer.current = window.setTimeout(() => {
      void doBrowse(
        path,
        q ? { q, keepFilter: true, recursive: recursiveSearch || undefined } : undefined,
      );
    }, 300);
  };

  const loadMoreEntries = async () => {
    if (!browse || loadingMore) return;
    setLoadingMore(true);
    const nextOffset = entryOffset + BROWSE_LIMIT;
    try {
      const res = await browseFolder(path, {
        limit: BROWSE_LIMIT,
        offset: nextOffset,
        ...(serverQ ? { q: serverQ } : {}),
        ...(serverRecursive ? { recursive: true } : {}),
      });
      setEntryOffset(nextOffset);
      setShowAllEntries(true);
      setBrowse((prev) => {
        if (!prev) return res;
        const merge = <T extends { path: string }>(a: T[], b: T[]): T[] => {
          const byPath = new Map(a.map((x) => [x.path, x]));
          b.forEach((x) => byPath.set(x.path, x));
          return [...byPath.values()];
        };
        return {
          ...res,
          folders: merge(prev.folders, res.folders),
          files: merge(prev.files, res.files),
        };
      });
    } catch (err) {
      toast.error(String(err));
    } finally {
      setLoadingMore(false);
    }
  };

  useEffect(
    () => () => {
      if (searchTimer.current !== null) window.clearTimeout(searchTimer.current);
    },
    []
  );

  const needle = filter.trim().toLowerCase();
  const visibleFolders = needle
    ? (browse?.folders ?? []).filter((f) => f.name.toLowerCase().includes(needle))
    : (browse?.folders ?? []);
  const visibleFiles = needle
    ? (browse?.files ?? []).filter((f) => f.name.toLowerCase().includes(needle))
    : (browse?.files ?? []);
  const renderedFolders = showAllEntries
    ? visibleFolders
    : visibleFolders.slice(0, ENTRY_RENDER_CAP);
  const renderedFiles = showAllEntries
    ? visibleFiles
    : visibleFiles.slice(0, ENTRY_RENDER_CAP);
  const entriesCapped =
    !showAllEntries &&
    (visibleFolders.length > ENTRY_RENDER_CAP ||
      visibleFiles.length > ENTRY_RENDER_CAP);

  const breadcrumbs = (() => {
    const raw = (browse?.path ?? "").replace(/\//g, "\\");
    if (!raw) return [] as { label: string; path: string }[];
    const parts: { label: string; path: string }[] = [];
    if (raw.startsWith("\\\\")) {
      const segments = raw.split("\\").filter(Boolean);
      let current = "\\\\";
      for (const segment of segments) {
        current = `${current}\\${segment}`;
        parts.push({ label: segment, path: current });
      }
      return parts;
    }
    const drive = raw.match(/^[A-Za-z]:\\?/)?.[0] ?? "";
    const rest = drive ? raw.slice(drive.length).split("\\").filter(Boolean) : raw.split("\\").filter(Boolean);
    if (drive) parts.push({ label: drive.replace(/\\$/, ""), path: drive });
    let current = drive;
    for (const segment of rest) {
      current = current ? `${current.replace(/\\$/, "")}\\${segment}` : segment;
      parts.push({ label: segment, path: current });
    }
    return parts;
  })();

  // Run the initial listing exactly once on mount. Guarding with a ref (rather
  // than depending on `doBrowse`) prevents an infinite re-render loop: the toast
  // store updates on every toast, which can change `doBrowse`'s identity and
  // otherwise re-trigger the effect forever, spamming the UI.
  const didInit = useRef(false);
  useEffect(() => {
    if (didInit.current) return;
    didInit.current = true;
    doBrowse("");
  }, [didInit]);

  return (
    <div className="rounded-lg border border-border bg-bg-elev p-4">
      <div className="mb-3 flex items-center gap-2 text-sm font-medium text-text-dim">
        <FolderOpen size={16} />
        <span className="flex-1">Folder picker (backend host)</span>
        {onAddFiles && (
          <button
            type="button"
            className="ui-btn ui-btn-secondary text-xs"
            style={{ padding: "4px 10px" }}
            disabled={visibleFiles.filter((f) => f.is_media).length === 0}
            onClick={() => onAddFiles(visibleFiles.filter((f) => f.is_media))}
            title="Adds every media file matching the current filter on this page of results"
          >
            Add all visible ({visibleFiles.filter((f) => f.is_media).length})
          </button>
        )}
        {onPickFolder && (
          <button
            type="button"
            className="ui-btn ui-btn-primary text-xs"
            style={{ padding: "4px 10px" }}
            disabled={!browse}
            onClick={() => browse && onPickFolder(browse.path)}
          >
            Use this folder
          </button>
        )}
      </div>

      {recents.length > 0 && (
        <div className="mb-3 flex flex-wrap items-center gap-1.5">
          <span className="flex items-center gap-1 text-[11px] uppercase tracking-wide text-text-dim">
            <Clock size={12} /> Recent
          </span>
          {recents.map((entry) => (
            <Tooltip key={entry.path} label={entry.path} side="bottom">
              <button
                type="button"
                onClick={() => doBrowse(entry.path)}
                className="flex max-w-[220px] items-center gap-1.5 rounded-full border border-border bg-bg px-2.5 py-1 text-xs text-text-dim hover:border-accent hover:text-text"
                title={`${entry.path}${relativeTime(entry.at) ? ` - ${relativeTime(entry.at)}` : ""}`}
              >
                <span className="truncate">
                  {entry.path.split(/[\\/]/).filter(Boolean).slice(-1)[0] || entry.path}
                </span>
                {relativeTime(entry.at) && (
                  <span className="shrink-0 text-[10px] text-text-dim/70">
                    {relativeTime(entry.at)}
                  </span>
                )}
              </button>
            </Tooltip>
          ))}
        </div>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-1 rounded-md border border-border bg-bg px-2 py-1.5 text-xs text-text-dim">
        <button
          className="rounded px-1.5 py-0.5 text-accent hover:bg-bg-elev-2"
          onClick={() => doBrowse(browse?.parent ?? "")}
          disabled={!browse?.parent}
        >
          .. (up)
        </button>
        <span className="flex flex-wrap items-center gap-0.5 break-all">
          {breadcrumbs.length ? (
            breadcrumbs.map((part, index) => (
              <span key={part.path} className="flex items-center gap-0.5">
                {index > 0 && <span className="text-text-dim/50">/</span>}
                <button
                  type="button"
                  className="rounded px-1 py-0.5 text-accent hover:bg-bg-elev-2"
                  onClick={() => doBrowse(part.path)}
                  title={part.path}
                >
                  {part.label}
                </button>
              </span>
            ))
          ) : (
            "—"
          )}
        </span>
      </div>
      {browse?.drives && browse.drives.length > 0 && (
        <div className="mb-3 flex flex-wrap items-center gap-1">
          <span className="mr-1 text-[11px] uppercase tracking-wide text-text-dim">
            Drives
          </span>
          {browse.drives.map((drive) => (
            <Tooltip key={drive} label={`Browse ${drive}`} side="bottom">
              <button
                type="button"
                onClick={() => doBrowse(drive)}
                className={`rounded-full border px-2.5 py-1 text-xs hover:border-accent hover:text-accent ${
                  browse.path.toLowerCase().startsWith(drive.toLowerCase())
                    ? "border-accent text-accent"
                    : "border-border bg-bg text-text-dim"
                }`}
              >
                {drive}
              </button>
            </Tooltip>
          ))}
        </div>
      )}

      <div className="mb-3 flex gap-2">
        <input
          type="text"
          aria-label="Filter this folder by name"
          className="flex-1 rounded-md border border-border bg-bg px-2 py-1.5 text-xs"
          placeholder="Filter this folder by name"
          value={filter}
          onChange={(e) => onFilterInput(e.target.value)}
        />
        <label className="flex shrink-0 items-center gap-1 text-xs text-text-dim">
          <input
            type="checkbox"
            checked={recursiveSearch}
            onChange={(e) => {
              const v = e.target.checked;
              setRecursiveSearch(v);
              if (browse?.truncated && filter.trim()) {
                void doBrowse(path, { q: filter.trim(), keepFilter: true, recursive: v || undefined });
              }
            }}
          />
          Include subfolders
        </label>
      </div>
      <div className="mb-3 flex gap-2">
        <input
          type="text"
          aria-label="Paste a folder path"
          className="flex-1 rounded-md border border-border bg-bg px-2 py-1.5 text-xs"
          placeholder="Paste a folder path and press Enter"
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              const val = (e.target as HTMLInputElement).value.trim();
              if (val) doBrowse(val);
            }
          }}
        />
      </div>

      {browse?.truncated && (
        <p className="mb-2 text-xs text-warn">
          This folder is too large to list fully ({browse.total_folders ?? browse.folders.length}{" "}
          folders, {browse.total_files ?? browse.files.length} files — showing the first{" "}
          {BROWSE_LIMIT} of each). Type in the filter to search the whole folder.
        </p>
      )}
      {browse?.scanned_capped && (
        <p className="mb-2 text-xs text-warn">
          Search stopped after scanning 20,000 entries - narrow the filter.
        </p>
      )}

      <div className="max-h-72 overflow-auto rounded-md border border-border bg-bg p-1">
        {busy && (
          <div className="p-3 text-xs text-text-dim" role="status">
            Loading…
          </div>
        )}
        {!busy && browse && (
          <ul>
            {renderedFolders.map((f) => (
              <li key={f.path}>
                <button
                  className="flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm text-accent hover:bg-bg-elev-2"
                  onClick={() => (onPickFolder ? onPickFolder(f.path) : void doBrowse(f.path))}
                >
                  <Folder size={15} />
                  <span className="flex-1 truncate" dir="auto" title={f.path}>
                    {middleTruncate(f.name)}
                  </span>
                  <ChevronRight size={14} className="opacity-60" />
                </button>
              </li>
            ))}
            {renderedFiles.map((f) => (
              <li key={f.path}>
                <button
                  type="button"
                  disabled={!f.is_media}
                  className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-sm ${
                    f.is_media
                      ? "cursor-pointer hover:bg-bg-elev-2"
                      : "opacity-50"
                  }`}
                  onClick={() => f.is_media && onAddFile(f)}
                >
                  {(() => {
                    const Icon =
                      f.kind === "video"
                        ? FileVideo
                        : f.kind === "image"
                        ? FileImage
                        : f.kind === "audio"
                        ? FileAudio
                        : f.kind === "document"
                        ? FileText
                        : File;
                    return <Icon size={15} className="shrink-0 text-text-dim" />;
                  })()}
                  <span className="flex-1 truncate" dir="auto" title={f.path}>
                    {middleTruncate(f.name)}
                  </span>
                  <span className="text-[10px] uppercase text-text-dim">
                    {f.kind}
                  </span>
                  {f.is_media && (
                    <Tooltip label="Add to analysis">
                      <span className="flex items-center gap-1 rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-semibold text-accent">
                        <Plus size={11} /> add
                      </span>
                    </Tooltip>
                  )}
                </button>
              </li>
            ))}
            {entriesCapped && (
              <li>
                <button
                  type="button"
                  className="w-full rounded px-2 py-1.5 text-left text-xs text-accent hover:bg-bg-elev-2"
                  onClick={() => setShowAllEntries(true)}
                >
                  Show all entries ({visibleFolders.length} folders,{" "}
                  {visibleFiles.length} files) — large folders may scroll slowly
                </button>
              </li>
            )}
            {visibleFolders.length === 0 && visibleFiles.length === 0 && (
              <li>
                <div className="ui-empty">
                  {needle ? "No matching files here." : "Empty folder."}
                </div>
              </li>
            )}
          </ul>
        )}
      </div>
      {browse?.truncated && (
        <button
          type="button"
          className="ui-btn ui-btn-secondary mt-2 w-full"
          disabled={loadingMore}
          onClick={() => {
            void loadMoreEntries();
          }}
        >
          {loadingMore ? "Loading more…" : "Load more entries"}
        </button>
      )}
    </div>
  );
}
