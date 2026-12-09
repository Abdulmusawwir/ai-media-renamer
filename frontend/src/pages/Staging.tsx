import { PageHeader } from "../components/PageHeader";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getSortedRowModel,
  useReactTable,
  type RowSelectionState,
  type SortingState,
  type FilterFn,
} from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  PieChart,
  Pie,
  Cell,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import {
  Download,
  Upload,
  Save,
  Tag,
  ArrowRight,
  Layers,
} from "lucide-react";
import { getThumbnail, type StagedAsset } from "../api/client";
import {
  useStaging,
  useBulkUpdateStaging,
  useImportStagingCsv,
  useSaveStaging,
  downloadStagingCsv,
} from "../hooks/api";
import { useStore, useToast } from "../store";
import { Skeleton, SkeletonRows, Spinner } from "../components/Skeleton";
import { middleTruncate } from "../utils/middleTruncate";
import { hiddenSelectedCount, rangeIdsBetween, rowIdFor } from "../utils/stagingSelection";
import { ShortcutsHelpPanel } from "../components/ShortcutsHelp";

const PIE_COLORS = [
  "#3b82f6",
  "#22c55e",
  "#f59e0b",
  "#ef4444",
  "#a855f7",
  "#14b8a6",
  "#ec4899",
  "#84cc16",
];

const columnHelper = createColumnHelper<StagedAsset>();

/**
 * Identity for selection/bulk/delete: the full original path when the asset
 * has one, so two files that share a basename in different folders are
 * distinct rows (DESIGN.md rule 10). Path-less CSV-imported rows carry a
 * server-assigned `asset_id` instead; the filename is only a last-resort
 * fallback for rows that have neither.
 */
function assetKey(asset: StagedAsset): string {
  return asset.original_path || asset.asset_id || asset.original_name;
}

// Case-insensitive match across the most relevant text columns.
const globalFilterFn: FilterFn<StagedAsset> = (row, _columnId, value) => {
  const q = String(value).toLowerCase().trim();
  if (!q) return true;
  const a = row.original;
  const hay = [
    a.original_name,
    a.staged_name,
    a.category,
    (a.tags ?? []).join(" "),
    a.description ?? "",
  ]
    .join(" ")
    .toLowerCase();
  return hay.includes(q);
};

const CELL_INPUT_CLASS =
  "w-full rounded border border-transparent bg-transparent px-1 py-0.5 text-sm hover:border-border focus:border-accent focus:bg-bg";

/**
 * Tags cell with local draft text while focused: parsing on every keystroke
 * used to swallow typed commas, making a second tag impossible to type.
 * Parses into the tag list on blur/Enter; re-syncs from the row otherwise.
 */
function TagsCell({
  tags,
  onCommit,
  ariaLabel,
  tabIndex,
}: {
  tags: string[];
  onCommit: (tags: string[]) => void;
  ariaLabel?: string;
  tabIndex?: number;
}) {
  const [draft, setDraft] = useState(tags.join(", "));
  const focusedRef = useRef(false);
  const joined = tags.join(", ");
  useEffect(() => {
    if (!focusedRef.current) setDraft(joined);
  }, [joined]);
  return (
    <input
      aria-label={ariaLabel}
      tabIndex={tabIndex}
      className={CELL_INPUT_CLASS}
      value={draft}
      onFocus={() => {
        focusedRef.current = true;
      }}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={(e) => {
        focusedRef.current = false;
        const parsed = e.target.value
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean);
        setDraft(parsed.join(", "));
        onCommit(parsed);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}

/**
 * Category cell with inline custom entry ("+ New category..."). Typed values
 * reject path separators because the category becomes a folder name at
 * commit time (engine uses it raw).
 */
function CategoryCell({
  value,
  options,
  onCommit,
  labelName,
  tabIndex,
}: {
  value: string;
  options: string[];
  onCommit: (category: string) => void;
  labelName?: string;
  tabIndex?: number;
}) {
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");
  if (adding) {
    return (
      <input
        autoFocus
        tabIndex={tabIndex}
        aria-label={labelName ? `New category for ${labelName}` : "New category name"}
        className={CELL_INPUT_CLASS}
        value={draft}
        placeholder="New category"
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            const v = draft.trim();
            if (v && !/[/\\:*?"<>|]/.test(v)) {
              onCommit(v);
              setAdding(false);
            }
          } else if (e.key === "Escape") {
            setAdding(false);
          }
        }}
        onBlur={() => setAdding(false)}
      />
    );
  }
  const opts = value && !options.includes(value) ? [value, ...options] : options;
  return (
    <select
      aria-label={labelName ? `Category for ${labelName}` : undefined}
      tabIndex={tabIndex}
      className={CELL_INPUT_CLASS}
      value={value}
      onChange={(e) => {
        if (e.target.value === "__new__") {
          setDraft("");
          setAdding(true);
        } else {
          onCommit(e.target.value);
        }
      }}
    >
      <option value="">—</option>
      {opts.map((c) => (
        <option key={c} value={c}>
          {c}
        </option>
      ))}
      <option value="__new__">+ New category…</option>
    </select>
  );
}

export default function Staging() {
  const navigate = useNavigate();
  const toast = useToast();
  const query = useStaging(true);
  const categories = useStore((s) => s.categories);
  const bulk = useBulkUpdateStaging();
  const save = useSaveStaging();
  const importCsv = useImportStagingCsv();

  const serverRows = query.data?.assets ?? [];
  const [rows, setRows] = useState<StagedAsset[]>([]);
  // Selection lives in the shared store so the Commit page can offer
  // "selected rows only" with the same row identities (assetKey-based).
  const rowSelection = useStore((s) => s.stagingSelection);
  const setRowSelection = useStore((s) => s.setStagingSelection);
  const [sorting, setSorting] = useState<SortingState>([]);
  const [globalFilter, setGlobalFilter] = useState("");
  const [bulkCategory, setBulkCategory] = useState<string>("");
  const [bulkNewCategory, setBulkNewCategory] = useState<string>("");
  const [bulkTag, setBulkTag] = useState<string>("");
  const lastClicked = useRef<string | null>(null);
  const deletedRowsRef = useRef<Array<{ index: number; row: StagedAsset }>>([]);
  const parentRef = useRef<HTMLDivElement>(null);
  // Tracks unsaved local edits and debounces a server write so the backend
  // stays the source of truth (edits are never lost when navigating away).
  const dirtyRef = useRef(false);
  const saveTimer = useRef<number | null>(null);
  // Single-flight autosave state machine (see flushSave below): edits made
  // during a flight bump the generation and are re-saved by the same loop,
  // so a refetch can never overwrite in-flight typing.
  const [saveStatus, setSaveStatus] = useState<"idle" | "saving" | "unsaved" | "saved" | "failed">("idle");
  const [savedAt, setSavedAt] = useState("");
  const [showGoAnyway, setShowGoAnyway] = useState(false);
  const savePromiseRef = useRef<Promise<boolean> | null>(null);
  const saveGenRef = useRef(0);
  const [pendingHiddenAction, setPendingHiddenAction] = useState<
    | { type: "delete" }
    | { type: "bulk"; category: string }
    | { type: "tagadd"; tag: string }
    | null
  >(null);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const shortcutsButtonRef = useRef<HTMLButtonElement>(null);
  // Mirror of `rows` for the unmount flush (refs survive past render scope).
  const latestRows = useRef<StagedAsset[]>(rows);
  latestRows.current = rows;
  // Hover preview: React state holds only the image src. Position lives in
  // refs and is written straight to the DOM node on mousemove, so sweeping
  // the cursor across a large table does not re-render the page per move
  // (DESIGN.md rule 13).
  const [hoverThumbSrc, setHoverThumbSrc] = useState<string | null>(null);
  const hoverThumbRef = useRef<HTMLDivElement>(null);
  const hoverPosRef = useRef({ x: 0, y: 0 });
  const thumbCacheRef = useRef(new Map<string, string>());
  const thumbPendingRef = useRef(new Set<string>());
  const hoverPathRef = useRef<string | null>(null);
  // Keyboard grid state (row-level roving tabindex; see focusVisibleRow).
  // The ref mirrors the state so memoized column cells read the CURRENT
  // active row at render time without recreating column definitions.
  const [activeVisibleIndex, setActiveVisibleIndexState] = useState<number | null>(null);
  const activeVisibleIndexRef = useRef<number | null>(null);
  const anchorIdRef = useRef<string | null>(null);
  const visibleIdsRef = useRef<string[]>([]);
  const pendingFocusIdRef = useRef<string | null>(null);
  const setActiveVisibleIndex = (index: number | null) => {
    activeVisibleIndexRef.current = index;
    setActiveVisibleIndexState(index);
  };
  const controlTabIndex = (rowId: string): number => {
    const active = activeVisibleIndexRef.current;
    if (active === null) return 0;
    return visibleIdsRef.current[active] === rowId ? 0 : -1;
  };

  // Sync server rows into local editable state when the query resolves.
  const [syncedKey, setSyncedKey] = useState<string>("");
  const key = String(query.dataUpdatedAt);
  if (key !== syncedKey && serverRows.length > 0) {
    // Never let a refetch (e.g. the one our own save triggers) overwrite
    // local edits that are dirty or still being saved. While guarded, the
    // key stays unsynced and this re-checks on the next render; once the
    // save loop finishes, the server content equals the saved local rows.
    if (!dirtyRef.current && !savePromiseRef.current) {
      setRows(serverRows.map((a) => ({ ...a, tags: a.tags ?? [] })));
      setSyncedKey(key);
    }
  }

  const categoryOptions = useMemo(() => {
    const set = new Set<string>(categories);
    rows.forEach((r) => r.category && set.add(r.category));
    return Array.from(set).sort();
  }, [categories, rows]);

  const updateRow = (idx: number, patch: Partial<StagedAsset>) => {
    dirtyRef.current = true;
    setRows((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
  };

  // Save payloads strip the client-only selection flag and base64
  // thumbnails: the server merge-preserves thumbnails by stable identity,
  // so autosaves stay small even with hundreds of rows.
  const cleanRowsForSave = (source: StagedAsset[]): StagedAsset[] =>
    source.map(({ selected: _s, base64_data: _b, ...rest }) => rest) as StagedAsset[];

  // Single-flight saver: one PUT at a time, always the newest snapshot.
  // Edits made during a flight bump saveGenRef (in the schedule effect);
  // the loop re-saves immediately instead of letting the refetch overwrite
  // them. dirty clears only when the saved generation is still current.
  const flushSave = useCallback(async (): Promise<boolean> => {
    if (savePromiseRef.current) return savePromiseRef.current;
    const run = async (): Promise<boolean> => {
      setShowGoAnyway(false);
      setSaveStatus("saving");
      try {
        for (;;) {
          const genAtStart = saveGenRef.current;
          await save.mutateAsync(cleanRowsForSave(latestRows.current));
          if (saveGenRef.current === genAtStart) {
            dirtyRef.current = false;
            setSavedAt(new Date().toLocaleTimeString());
            setSaveStatus("saved");
            return true;
          }
        }
      } catch (err) {
        setSaveStatus("failed");
        setShowGoAnyway(true);
        toast.error(`Could not save staging: ${String(err)}`);
        return false;
      }
    };
    const promise = run();
    savePromiseRef.current = promise;
    try {
      return await promise;
    } finally {
      if (savePromiseRef.current === promise) savePromiseRef.current = null;
    }
  }, [save, toast]);

  // Debounced autosave scheduling: server-driven syncs never set dirtyRef,
  // so they cannot form a save loop.
  useEffect(() => {
    if (!dirtyRef.current) return;
    saveGenRef.current += 1;
    if (!savePromiseRef.current) setSaveStatus("unsaved");
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      void flushSave();
    }, 600);
    return () => {
      if (saveTimer.current) window.clearTimeout(saveTimer.current);
    };
  }, [rows, flushSave]);

  // Backstop flush if the page ever truly unmounts (keep-alive normally
  // prevents this). Errors are swallowed here only: the page is gone, so
  // there is no UI left to report to - the status slot covers live failures.
  useEffect(() => {
    return () => {
      if (dirtyRef.current) {
        save.mutateAsync(cleanRowsForSave(latestRows.current)).catch(() => {});
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Row-selection keys ARE row ids (see getRowId below: assetKey-based), so
  // selection survives sorting/filtering by identity, not by position.
  const selectedKeys = useMemo(
    () => Object.keys(rowSelection).filter((k) => rowSelection[k]),
    [rowSelection]
  );

  const columns = useMemo(
    () => [
      columnHelper.display({
        id: "select",
        enableSorting: false,
        header: ({ table }) => {
          // Header checkbox operates on VISIBLE rows only and preserves any
          // hidden selection (surfaced separately in the toolbar count).
          const visibleIds = table.getRowModel().rows.map((r) => r.id);
          const sel = table.getState().rowSelection;
          const visibleSelected = visibleIds.filter((id) => sel[id]);
          const allVisible = visibleIds.length > 0 && visibleSelected.length === visibleIds.length;
          const someVisible = visibleSelected.length > 0 && !allVisible;
          return (
            <input
              type="checkbox"
              aria-label="Select all visible rows"
              checked={allVisible}
              ref={(el) => {
                if (el) el.indeterminate = someVisible;
              }}
              onChange={(e) => {
                const checked = e.target.checked;
                setRowSelection((prev) => {
                  const next = { ...prev };
                  visibleIds.forEach((id) => {
                    if (checked) next[id] = true;
                    else delete next[id];
                  });
                  return next;
                });
              }}
            />
          );
        },
        cell: ({ row }) => (
          <input
            type="checkbox"
            aria-label={`Select ${row.original.original_name}`}
            tabIndex={controlTabIndex(row.id)}
            checked={row.getIsSelected()}
            onChange={row.getToggleSelectedHandler()}
          />
        ),
      }),
      columnHelper.accessor("original_name", {
        header: "Original",
        // Middle-truncate with the full path on hover, so same-basename
        // files in different folders (and names differing only at the
        // end) stay distinguishable (DESIGN.md rules 9-10).
        cell: (info) => {
          const name = info.getValue() ?? "";
          const fullPath = info.row.original.original_path || name;
          return (
            <span
              className="block max-w-[260px] truncate text-text-dim"
              dir="auto"
              title={fullPath}
            >
              {middleTruncate(name)}
            </span>
          );
        },
      }),
      columnHelper.accessor("staged_name", {
        header: "Proposed filename",
        cell: (info) => (
          <input
            dir="auto"
            aria-label={`Proposed filename for ${info.row.original.original_name}`}
            tabIndex={controlTabIndex(info.row.id)}
            className="w-full rounded border border-transparent bg-transparent px-1 py-0.5 text-sm hover:border-border focus:border-accent focus:bg-bg"
            value={info.getValue() ?? ""}
            onChange={(e) =>
              updateRow(info.row.index, { staged_name: e.target.value })
            }
          />
        ),
      }),
      columnHelper.accessor("category", {
        header: "Category",
        cell: (info) => (
          <CategoryCell
            value={info.getValue() ?? ""}
            options={categoryOptions}
            labelName={info.row.original.original_name}
            tabIndex={controlTabIndex(info.row.id)}
            onCommit={(category) => updateRow(info.row.index, { category })}
          />
        ),
      }),
      columnHelper.accessor("tags", {
        header: "Tags",
        cell: (info) => (
          <TagsCell
            tags={info.getValue() ?? []}
            ariaLabel={`Tags for ${info.row.original.original_name}`}
            tabIndex={controlTabIndex(info.row.id)}
            onCommit={(tags) => updateRow(info.row.index, { tags })}
          />
        ),
      }),
      columnHelper.accessor("description", {
        header: "Description",
        cell: (info) => (
          <input
            aria-label={`Description for ${info.row.original.original_name}`}
            tabIndex={controlTabIndex(info.row.id)}
            className="w-full rounded border border-transparent bg-transparent px-1 py-0.5 text-sm hover:border-border focus:border-accent focus:bg-bg"
            value={info.getValue() ?? ""}
            onChange={(e) =>
              updateRow(info.row.index, { description: e.target.value })
            }
          />
        ),
      }),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [categoryOptions, rows]
  );

  const table = useReactTable({
    data: rows,
    columns,
    state: { rowSelection, sorting, globalFilter },
    onRowSelectionChange: setRowSelection,
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    globalFilterFn,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getRowId: (row, index) => rowIdFor(row, index),
  });

  const visibleRows = table.getRowModel().rows;
  visibleIdsRef.current = visibleRows.map((r) => r.id);

  const rowVirtualizer = useVirtualizer({
    count: visibleRows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 44,
    overscan: 12,
  });

  const virtualItems = rowVirtualizer.getVirtualItems();
  const paddingTop = virtualItems.length > 0 ? virtualItems[0].start : 0;
  const paddingBottom =
    virtualItems.length > 0
      ? rowVirtualizer.getTotalSize() -
        virtualItems[virtualItems.length - 1].end
      : 0;

  const handleRowClick = (e: React.MouseEvent, visibleIndex: number) => {
    const tag = (e.target as HTMLElement).tagName;
    if (
      tag === "INPUT" ||
      tag === "SELECT" ||
      tag === "BUTTON" ||
      tag === "TEXTAREA"
    ) {
      return;
    }
    const clicked = visibleRows[visibleIndex];
    if (!clicked) return;
    const clickedId = clicked.id;
    setActiveVisibleIndex(visibleIndex);
    const meta = e.metaKey || e.ctrlKey;
    const shift = e.shiftKey;
    setRowSelection((prev) => {
      const next: RowSelectionState = { ...prev };
      if (shift && lastClicked.current !== null) {
        // Range over the CURRENT visible (sorted/filtered) order; if the
        // anchor was filtered out, fall through to a plain click.
        const range = rangeIdsBetween(
          visibleRows.map((r) => r.id),
          lastClicked.current,
          clickedId,
        );
        if (range) {
          range.forEach((id) => {
            next[id] = true;
          });
          return next;
        }
      }
      if (meta) {
        next[clickedId] = !prev[clickedId];
      } else {
        Object.keys(next).forEach((k) => {
          next[k] = false;
        });
        next[clickedId] = true;
      }
      return next;
    });
    if (!shift) {
      lastClicked.current = clickedId;
      anchorIdRef.current = clickedId;
    }
  };

  // Move keyboard focus to a visible row (scrolling the virtual window if
  // needed) and optionally extend selection from the anchor over the
  // visible slice. Focus lands via pendingFocusIdRef once the row renders.
  const focusVisibleRow = (visibleIndex: number, extend = false) => {
    const row = visibleRows[visibleIndex];
    if (!row) return;
    setActiveVisibleIndex(visibleIndex);
    if (extend && anchorIdRef.current) {
      const range = rangeIdsBetween(
        visibleRows.map((r) => r.id),
        anchorIdRef.current,
        row.id,
      );
      if (range) {
        const next: RowSelectionState = {};
        range.forEach((id) => {
          next[id] = true;
        });
        setRowSelection(next);
      }
    } else {
      anchorIdRef.current = row.id;
    }
    rowVirtualizer.scrollToIndex(visibleIndex, { align: "auto" });
    pendingFocusIdRef.current = row.id;
  };

  const handleRowKeyDown = (e: React.KeyboardEvent<HTMLElement>, visibleIndex: number) => {
    const currentTarget = e.currentTarget;
    const target = e.target as HTMLElement;
    if (
      e.key === "Escape" &&
      target !== currentTarget &&
      (target.tagName === "INPUT" || target.tagName === "SELECT" || target.tagName === "TEXTAREA")
    ) {
      target.blur();
      currentTarget.focus({ preventScroll: true });
      return;
    }
    if (target !== currentTarget) return;
    const lastIndex = visibleRows.length - 1;
    if (lastIndex < 0) return;
    const current = activeVisibleIndexRef.current ?? visibleIndex;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      focusVisibleRow(
        Math.min(lastIndex, Math.max(0, current + (e.key === "ArrowDown" ? 1 : -1))),
        e.shiftKey,
      );
    } else if (e.key === "PageDown") {
      e.preventDefault();
      focusVisibleRow(Math.min(lastIndex, current + 10), e.shiftKey);
    } else if (e.key === "PageUp") {
      e.preventDefault();
      focusVisibleRow(Math.max(0, current - 10), e.shiftKey);
    } else if (e.key === "Home") {
      e.preventDefault();
      focusVisibleRow(0, e.shiftKey);
    } else if (e.key === "End") {
      e.preventDefault();
      focusVisibleRow(lastIndex, e.shiftKey);
    } else if (e.key === " ") {
      e.preventDefault();
      const id = visibleRows[visibleIndex]?.id;
      if (id) {
        anchorIdRef.current = id;
        setRowSelection((prev) => ({ ...prev, [id]: !prev[id] }));
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      const input = Array.from(currentTarget.querySelectorAll("input")).find(
        (el) => (el as HTMLInputElement).type !== "checkbox",
      );
      input?.focus();
    }
  };

  useEffect(() => {
    const pendingId = pendingFocusIdRef.current;
    if (!pendingId) return;
    const target = Array.from(
      parentRef.current?.querySelectorAll<HTMLElement>("tr[data-row-id]") ?? [],
    ).find((el) => el.dataset.rowId === pendingId);
    if (target) {
      pendingFocusIdRef.current = null;
      const idx = visibleRows.findIndex((r) => r.id === pendingId);
      if (idx >= 0) setActiveVisibleIndex(idx);
      target.focus({ preventScroll: true });
    } else if (!visibleRows.some((r) => r.id === pendingId)) {
      // Pending row is filtered out / gone: land on the scroll region.
      pendingFocusIdRef.current = null;
      parentRef.current?.focus({ preventScroll: true });
    }
  }, [visibleRows, activeVisibleIndex]);

  const handleRowEnter = (e: React.MouseEvent, asset: StagedAsset) => {
    hoverPosRef.current = { x: e.clientX, y: e.clientY };
    hoverPathRef.current = asset.original_path || null;
    const src = asset.base64_data ?? (asset as { thumbnail?: string }).thumbnail;
    if (typeof src === "string" && src.startsWith("data:image")) {
      setHoverThumbSrc(src);
      return;
    }
    // Thumb-less rows (draft-restored, CSV imports): regenerate on demand.
    const path = asset.original_path;
    if (!path) return;
    if (thumbCacheRef.current.has(path)) {
      const cached = thumbCacheRef.current.get(path) ?? "";
      if (cached) setHoverThumbSrc(cached);
      return;
    }
    // Video extraction takes ~0.6s: sweeping the pointer over one row must
    // not queue duplicate FFmpeg jobs for the same file.
    if (thumbPendingRef.current.has(path)) return;
    thumbPendingRef.current.add(path);
    void getThumbnail(path)
      .then((res) => {
        thumbCacheRef.current.set(path, res.base64_data);
        if (res.base64_data && hoverPathRef.current === path) {
          setHoverThumbSrc(res.base64_data);
        }
      })
      .catch(() => {
        /* no preview available for this file - hover simply shows nothing */
      })
      .finally(() => {
        thumbPendingRef.current.delete(path);
      });
  };

  const performDelete = useCallback(
    (keys: string[]) => {
      if (keys.length === 0) return;
      const keySet = new Set(keys);
      const removed = rows
        .map((row, index) => ({ index, row }))
        .filter(({ row, index }) => keySet.has(rowIdFor(row, index)));
      deletedRowsRef.current = removed;
      const remaining = rows.filter((r, idx) => !keySet.has(rowIdFor(r, idx)));
      setRows(remaining);
      if (remaining.length && removed.length) {
        const targetIdx = Math.max(
          0,
          Math.min(removed[0].index, remaining.length - 1),
        );
        pendingFocusIdRef.current = rowIdFor(remaining[targetIdx], targetIdx);
      } else if (!remaining.length) {
        pendingFocusIdRef.current = "__container__";
      }
      setRowSelection((prev) => {
        const next = { ...prev };
        keys.forEach((k) => {
          delete next[k];
        });
        return next;
      });
      dirtyRef.current = true;
      lastClicked.current = null;
      toast.success(`Removed ${removed.length} row(s).`);
    },
    [rows, toast],
  );

  const visibleHiddenCount = useCallback(
    (keys: string[]) => {
      const visibleIds = new Set(visibleRows.map((r) => r.id));
      return keys.filter((k) => !visibleIds.has(k)).length;
    },
    [visibleRows],
  );

  // Global keyboard hooks: delete selected rows / undo delete / escape.
  useEffect(() => {
    const onDelete = () => {
      if (selectedKeys.length === 0) {
        toast.info("No rows selected.");
        return;
      }
      if (visibleHiddenCount(selectedKeys) > 0) {
        setPendingHiddenAction({ type: "delete" });
        return;
      }
      performDelete(selectedKeys);
    };
    const onUndoDelete = () => {
      const removed = deletedRowsRef.current;
      if (removed.length === 0) {
        toast.info("Nothing to undo.");
        return;
      }
      deletedRowsRef.current = [];
      setRows((prev) => {
        const next = [...prev];
        for (const { index, row } of [...removed].sort((a, b) => a.index - b.index)) {
          next.splice(Math.min(index, next.length), 0, row);
        }
        return next;
      });
      dirtyRef.current = true;
      setRowSelection(
        Object.fromEntries(removed.map(({ index, row }) => [rowIdFor(row, index), true])),
      );
      const firstRestored = [...removed].sort((a, b) => a.index - b.index)[0];
      if (firstRestored) {
        pendingFocusIdRef.current = rowIdFor(firstRestored.row, firstRestored.index);
        anchorIdRef.current = pendingFocusIdRef.current;
      }
      toast.success(`Restored ${removed.length} row(s).`);
    };
    const onEscape = () => {
      setHoverThumbSrc(null);
      setPendingHiddenAction(null);
    };
    window.addEventListener("amr:delete-selected", onDelete);
    window.addEventListener("amr:undo-delete", onUndoDelete);
    window.addEventListener("amr:escape", onEscape);
    return () => {
      window.removeEventListener("amr:delete-selected", onDelete);
      window.removeEventListener("amr:undo-delete", onUndoDelete);
      window.removeEventListener("amr:escape", onEscape);
    };
  }, [performDelete, selectedKeys, toast, visibleHiddenCount]);

  const effectiveBulkCategory = () => bulkNewCategory.trim() || bulkCategory;

  const performBulk = async (keys: string[], category: string) => {
    const keySet = new Set(keys);
    try {
      // Server keys are path/asset_id identities; row ids may carry the
      // legacy positional fallback, which the server cannot match - map
      // selected rows to their assetKey for the payload.
      const payloadKeys = rows
        .map((row, index) => ({ row, index }))
        .filter(({ row, index }) => keySet.has(rowIdFor(row, index)))
        .map(({ row }) => assetKey(row));
      const res = await bulk.mutateAsync({
        selected: payloadKeys,
        updates: { category },
      });
      setRows((prev) =>
        prev.map((r, idx) =>
          keySet.has(rowIdFor(r, idx)) ? { ...r, category } : r
        )
      );
      dirtyRef.current = true;
      if (res.applied === 0) {
        toast.error("Category was not applied to any rows - the selection may have changed.");
      } else if (res.applied < keys.length) {
        toast.info(`Applied category to ${res.applied} of ${keys.length} selected rows.`);
      } else {
        toast.success(`Applied category to ${res.applied} asset(s).`);
      }
    } catch (err) {
      toast.error(String(err));
    }
  };

  const applyBulk = async () => {
    const category = effectiveBulkCategory();
    if (selectedKeys.length === 0 || !category) {
      toast.error("Select rows and choose a category first.");
      return;
    }
    if (/[/\\:*?"<>|]/.test(category)) {
      toast.error("Category names cannot contain / \\ : * ? \" < > |");
      return;
    }
    if (visibleHiddenCount(selectedKeys) > 0) {
      setPendingHiddenAction({ type: "bulk", category });
      return;
    }
    await performBulk(selectedKeys, category);
  };

  const confirmHiddenAction = (mode: "all" | "visible") => {
    if (!pendingHiddenAction) return;
    const visibleIds = new Set(visibleRows.map((r) => r.id));
    const keys =
      mode === "all" ? selectedKeys : selectedKeys.filter((k) => visibleIds.has(k));
    const pending = pendingHiddenAction;
    setPendingHiddenAction(null);
    if (pending.type === "delete") {
      performDelete(keys);
    } else if (pending.type === "tagadd") {
      performBulkTag(keys, pending.tag);
    } else {
      void performBulk(keys, pending.category);
    }
  };

  const performBulkTag = (keys: string[], tag: string) => {
    const keySet = new Set(keys);
    const changed = rows.filter(
      (row, index) => keySet.has(rowIdFor(row, index)) && !(row.tags ?? []).includes(tag),
    ).length;
    setRows((prev) =>
      prev.map((r, idx) =>
        keySet.has(rowIdFor(r, idx)) && !(r.tags ?? []).includes(tag)
          ? { ...r, tags: [...(r.tags ?? []), tag] }
          : r,
      ),
    );
    dirtyRef.current = true;
    if (changed === 0) {
      toast.info(`Tag "${tag}" is already on every selected row.`);
    } else {
      toast.success(`Added tag "${tag}" to ${changed} row${changed === 1 ? "" : "s"}.`);
    }
  };

  const applyBulkTag = () => {
    const tag = bulkTag.trim().replace(/^,+\s*/, "");
    if (selectedKeys.length === 0 || !tag) {
      toast.error("Select rows and type a tag to add.");
      return;
    }
    if (visibleHiddenCount(selectedKeys) > 0) {
      setPendingHiddenAction({ type: "tagadd", tag });
      return;
    }
    performBulkTag(selectedKeys, tag);
  };

  const onSave = async () => {
    if (await flushSave()) {
      toast.success("Staging saved.");
    }
  };

  const goToCommit = async () => {
    if (dirtyRef.current || saveStatus === "saving" || saveStatus === "unsaved" || saveStatus === "failed") {
      const ok = await flushSave();
      if (!ok) return;
    }
    navigate("/commit");
  };

  const exportCsv = async () => {
    if (dirtyRef.current) {
      const ok = await flushSave();
      if (!ok) return;
    }
    try {
      await downloadStagingCsv();
    } catch (err) {
      toast.error(`Export failed: ${String(err)}`);
    }
  };

  const onImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const csv = await file.text();
      const res = await importCsv.mutateAsync(csv);
      toast.success(`Imported ${res.imported} asset(s).`);
      if (res.warnings?.length) {
        toast.info(
          `Import warnings: ${res.warnings[0]}${res.warnings.length > 1 ? ` (+${res.warnings.length - 1} more)` : ""}`,
        );
      }
      setRowSelection({});
      lastClicked.current = null;
    } catch (err) {
      toast.error(String(err));
    }
  };

  // Filter-aware chart: counts the VISIBLE rows, top 8 categories + Other,
  // so labels stay readable at 54 categories.
  const chartData = useMemo(() => {
    const counts = new Map<string, number>();
    visibleRows.forEach((r) => {
      const c = r.original.category || "uncategorized";
      counts.set(c, (counts.get(c) ?? 0) + 1);
    });
    const sorted = Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
    const top = sorted.slice(0, 8).map(([name, value]) => ({ name, value }));
    if (sorted.length > 8) {
      top.push({
        name: "Other",
        value: sorted.slice(8).reduce((sum, [, v]) => sum + v, 0),
      });
    }
    return top;
  }, [visibleRows]);

  // NOTE: This early return MUST come after every hook above is declared.
  // Returning before the hooks run would, on the next render (once loading
  // finishes), change the number of hooks React sees — tripping
  // "Rendered more hooks than during the previous render" (#310).
  if (query.isLoading) {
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

  return (
    <div className="space-y-4">
      <PageHeader
        icon={Layers}
        title="Staging"
        description="Review and edit AI suggestions before committing to disk."
        action={
          <button
            className="ui-btn ui-btn-primary"
            onClick={() => {
              void goToCommit();
            }}
          >
            Go to Commit <ArrowRight size={16} />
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

      {pendingHiddenAction && (
        <div
          className="flex flex-wrap items-center gap-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-sm"
          role="alert"
        >
          <span>
            {pendingHiddenAction.type === "delete"
              ? "Delete"
              : pendingHiddenAction.type === "tagadd"
                ? `Add tag "${pendingHiddenAction.tag}" to`
                : "Apply category to"}{" "}
            {selectedKeys.length} selected rows, including{" "}
            {hiddenSelectedCount(selectedKeys, visibleRows.map((r) => r.id))} hidden by the
            filter?
          </span>
          <button
            className="ui-btn ui-btn-danger"
            style={{ padding: "4px 10px" }}
            onClick={() => confirmHiddenAction("all")}
          >
            {pendingHiddenAction.type === "delete"
              ? "Delete all"
              : pendingHiddenAction.type === "tagadd"
                ? "Add to all"
                : "Apply to all"}
          </button>
          <button
            className="ui-btn ui-btn-secondary"
            style={{ padding: "4px 10px" }}
            onClick={() => confirmHiddenAction("visible")}
          >
            Visible rows only
          </button>
          <button
            className="ui-btn ui-btn-secondary"
            style={{ padding: "4px 10px" }}
            onClick={() => setPendingHiddenAction(null)}
          >
            Cancel
          </button>
        </div>
      )}

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-bg-elev p-3">
        <select
          aria-label="Bulk category"
          className="rounded-md border border-border bg-bg px-3 py-1.5 text-sm"
          value={bulkCategory}
          onChange={(e) => setBulkCategory(e.target.value)}
        >
          <option value="">Bulk category…</option>
          {categoryOptions.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <input
          type="text"
          aria-label="New bulk category"
          value={bulkNewCategory}
          onChange={(e) => setBulkNewCategory(e.target.value)}
          placeholder="or new category"
          className="w-36 rounded-md border border-border bg-bg px-3 py-1.5 text-sm placeholder:text-text-dim"
        />
        <button
          className="ui-btn ui-btn-secondary"
          onClick={applyBulk}
          disabled={bulk.isPending}
        >
          <Tag size={14} /> Apply to selected
        </button>
        <input
          type="text"
          aria-label="Tag to add to selected rows"
          value={bulkTag}
          onChange={(e) => setBulkTag(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") applyBulkTag();
          }}
          placeholder="or add tag"
          className="w-32 rounded-md border border-border bg-bg px-3 py-1.5 text-sm placeholder:text-text-dim"
        />
        <button
          className="ui-btn ui-btn-secondary"
          onClick={applyBulkTag}
          disabled={bulk.isPending}
        >
          Add tag
        </button>
        <span className="text-xs text-text-dim" role="status">
          {saveStatus === "saving"
            ? "Saving…"
            : saveStatus === "saved" && savedAt
              ? `Saved ${savedAt}`
              : saveStatus === "failed"
                ? "Save failed"
                : dirtyRef.current
                  ? "Unsaved changes"
                  : ""}
        </span>
        {saveStatus === "failed" && (
          <>
            <button
              className="ui-btn ui-btn-secondary"
              style={{ padding: "4px 10px" }}
              onClick={() => {
                void flushSave();
              }}
            >
              Retry save
            </button>
            {showGoAnyway && (
              <button
                className="ui-btn ui-btn-secondary"
                style={{ padding: "4px 10px" }}
                onClick={() => navigate("/commit")}
              >
                Go anyway
              </button>
            )}
          </>
        )}
        <span className="text-xs text-text-dim">
          {selectedKeys.length} selected
          {hiddenSelectedCount(selectedKeys, visibleRows.map((r) => r.id)) > 0 &&
            ` · ${hiddenSelectedCount(selectedKeys, visibleRows.map((r) => r.id))} hidden by filter`}
        </span>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          <input
            type="text"
            aria-label="Filter staged assets"
            value={globalFilter}
            onChange={(e) => setGlobalFilter(e.target.value)}
            placeholder="Filter by name / category / tag / description…"
            className="w-56 rounded-md border border-border bg-bg px-3 py-1.5 text-sm placeholder:text-text-dim"
          />
          {globalFilter && (
            <span className="text-xs text-text-dim">
              {visibleRows.length} of {rows.length}
            </span>
          )}
          <button
            className="ui-btn ui-btn-secondary"
            onClick={onSave}
            disabled={save.isPending}
          >
            <Save size={14} /> Save
          </button>
          <button
            className="ui-btn ui-btn-secondary"
            onClick={() => {
              void exportCsv();
            }}
          >
            <Download size={14} /> Export CSV
          </button>
          <label className="flex cursor-pointer items-center gap-1.5 rounded-md border border-border bg-bg-elev-2 px-3 py-1.5 text-sm hover:bg-bg">
            <Upload size={14} /> Import CSV
            <input
              type="file"
              accept=".csv"
              className="hidden"
              onChange={onImport}
            />
          </label>
          <button
            ref={shortcutsButtonRef}
            type="button"
            className="ui-btn ui-btn-secondary"
            aria-haspopup="dialog"
            aria-expanded={showShortcuts}
            onClick={() => setShowShortcuts((v) => !v)}
          >
            Keyboard shortcuts
          </button>
        </div>
      </div>

      {showShortcuts && (
        <ShortcutsHelpPanel
          onClose={() => {
            setShowShortcuts(false);
            shortcutsButtonRef.current?.focus();
          }}
        />
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-4">
        {/* Table */}
        <div
          ref={parentRef}
          tabIndex={activeVisibleIndex === null ? 0 : -1}
          role="region"
          aria-label="Staged assets table"
          onKeyDown={(e) => {
            if (
              e.target === e.currentTarget &&
              (e.key === "ArrowDown" || e.key === "ArrowRight")
            ) {
              e.preventDefault();
              focusVisibleRow(0);
            }
          }}
          className="ui-scroll max-h-[600px] max-w-full rounded-lg border border-border bg-bg-elev lg:col-span-3"
        >
          <table
            className="ui-table w-full border-collapse text-sm"
            role="grid"
            aria-rowcount={visibleRows.length}
            aria-colcount={columns.length}
          >
            <thead>
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id} role="row" className="border-b border-border">
                  {hg.headers.map((h) => {
                    const canSort = h.column.getCanSort();
                    const sorted = h.column.getIsSorted();
                    return (
                      <th
                        key={h.id}
                        aria-sort={
                          sorted === "asc"
                            ? "ascending"
                            : sorted === "desc"
                              ? "descending"
                              : undefined
                        }
                        className="sticky top-0 z-10 bg-bg-elev px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim"
                      >
                        <button
                          type="button"
                          disabled={!canSort}
                          onClick={canSort ? h.column.getToggleSortingHandler() : undefined}
                          className={`flex items-center gap-1 ${
                            canSort ? "cursor-pointer hover:text-text" : "cursor-default"
                          }`}
                        >
                          {flexRender(h.column.columnDef.header, h.getContext())}
                          {sorted === "asc" && <span aria-hidden="true">▲</span>}
                          {sorted === "desc" && <span aria-hidden="true">▼</span>}
                          {canSort && !sorted && (
                            <span className="opacity-40" aria-hidden="true">↕</span>
                          )}
                        </button>
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              {paddingTop > 0 && (
                <tr aria-hidden>
                  <td colSpan={columns.length} style={{ height: paddingTop }} />
                </tr>
              )}
              {virtualItems.map((vi) => {
                const row = visibleRows[vi.index];
                return (
                  <tr
                    key={row.id}
                    role="row"
                    aria-rowindex={vi.index + 1}
                    aria-selected={row.getIsSelected()}
                    data-visible-index={vi.index}
                    data-row-id={row.id}
                    tabIndex={vi.index === activeVisibleIndex ? 0 : -1}
                    onFocus={() => setActiveVisibleIndex(vi.index)}
                    onKeyDown={(e) => handleRowKeyDown(e, vi.index)}
                    className={`border-b border-border/60 hover:bg-bg-elev-2 ${
                      row.getIsSelected() ? "bg-accent/10" : ""
                    }`}
                    onClick={(e) => handleRowClick(e, vi.index)}
                    onMouseEnter={(e) => handleRowEnter(e, row.original)}
                    onMouseMove={(e) => {
                      hoverPosRef.current = { x: e.clientX, y: e.clientY };
                      const el = hoverThumbRef.current;
                      if (el) {
                        el.style.left = `${Math.min(e.clientX + 12, window.innerWidth - 200)}px`;
                        el.style.top = `${Math.min(e.clientY + 12, window.innerHeight - 200)}px`;
                      }
                    }}
                    onMouseLeave={() => {
                      hoverPathRef.current = null;
                      setHoverThumbSrc(null);
                    }}
                  >
                    {row.getVisibleCells().map((cell) => (
                      <td key={cell.id} className="px-3 py-1.5 align-top">
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </td>
                    ))}
                  </tr>
                );
              })}
              {paddingBottom > 0 && (
                <tr aria-hidden>
                  <td colSpan={columns.length} style={{ height: paddingBottom }} />
                </tr>
              )}
              {visibleRows.length === 0 && (
                <tr>
                  <td colSpan={columns.length}>
                    <div className="ui-empty">
                      <span className="ui-empty-icon"><Upload size={18} /></span>
                      {rows.length > 0 ? (
                        <>
                          <span>No staged assets match “{globalFilter}”.</span>
                          <button
                            className="ui-btn ui-btn-primary ui-empty-action"
                            onClick={() => setGlobalFilter("")}
                          >
                            Clear filter
                          </button>
                        </>
                      ) : (
                        <>
                          <span>No staged assets yet. Run an analysis to fill this table.</span>
                          <button className="ui-btn ui-btn-primary ui-empty-action" onClick={() => navigate("/analysis")}>
                            Run AI Analysis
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

        {/* Analytics */}
        <div className="ui-surface ui-chart-card">
          <div className="mb-2 text-sm font-medium text-text-dim">
            Category distribution
          </div>
          {chartData.length === 0 ? (
            <div className="py-10 text-center text-xs text-text-dim">
              <div className="ui-empty">No data</div>
            </div>
          ) : (
            <>
              <div
                className="h-48"
                role="img"
                aria-label={`Category distribution: ${chartData
                  .map((c) => `${c.name} ${c.value}`)
                  .join(", ")}`}
              >
                <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={chartData}
                    dataKey="value"
                    nameKey="name"
                    outerRadius={70}
                    label={(e: { name?: string; percent?: number }) =>
                      `${e.name} ${Math.round((e.percent ?? 0) * 100)}%`
                    }
                  >
                    {chartData.map((_, i) => (
                      <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      background: "#171a21",
                      border: "1px solid #2a2f3a",
                      borderRadius: 8,
                      fontSize: 12,
                    }}
                  />
                </PieChart>
                </ResponsiveContainer>
              </div>
              <ul className="sr-only">
                {chartData.map((c) => (
                  <li key={c.name}>
                    {c.name}: {c.value}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      </div>

      {hoverThumbSrc && (
        <div
          ref={hoverThumbRef}
          className="pointer-events-none fixed z-[60] w-48 rounded-md border border-border bg-bg-elev p-1 shadow-lg"
          style={{
            left: Math.min(hoverPosRef.current.x + 12, window.innerWidth - 200),
            top: Math.min(hoverPosRef.current.y + 12, window.innerHeight - 200),
          }}
        >
          <img
            src={hoverThumbSrc}
            alt="preview"
            className="h-40 w-full rounded object-contain"
          />
        </div>
      )}
    </div>
  );
}
