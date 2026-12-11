/**
 * Row-level keyboard navigation for the Staging grid (roving tabindex).
 *
 * The hook owns the active-row index, the Shift-range anchor and the pending
 * focus request. The page only supplies the visible row ids, what to do on
 * selection/edit, and the scroll container; focus is restored in an effect
 * once the target row has rendered, because virtualized rows can mount a
 * frame after the key event.
 *
 * Keys handled on a focused row: ArrowUp/ArrowDown, Home/End,
 * PageUp/PageDown, Space (toggle selection), Enter (edit the first field) and
 * Escape (leave a cell input and return to the row). The scroll container's
 * own ArrowDown/ArrowRight entry handling stays with the page.
 */
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type RefObject } from "react";

import { rangeIdsBetween } from "../../../utils/stagingSelection";

/** Pending-focus sentinel: land on the scroll container, not a row. */
const CONTAINER_FOCUS = "\u0000container";

export interface UseGridKeyboardOptions {
  /** Row ids in visible (sorted/filtered) order; index = visible index. */
  visibleIds: string[];
  /** Scroll a visible index into view (virtualizer). */
  scrollToIndex: (index: number) => void;
  /** Space: toggle selection for one row id. */
  onToggleSelection: (rowId: string) => void;
  /** Shift + move: replace the selection with the inclusive range. */
  onExtendSelection: (rowIds: string[]) => void;
  /** Enter: focus the row's first editable field. */
  onEditRow: (rowElement: HTMLElement) => void;
  /** Scroll container that holds the rendered rows. */
  containerRef: RefObject<HTMLElement | null>;
}

export interface GridKeyboard {
  activeVisibleIndex: number | null;
  setActiveVisibleIndex: (index: number | null) => void;
  focusVisibleRow: (visibleIndex: number, extend?: boolean) => void;
  onRowKeyDown: (e: KeyboardEvent<HTMLElement>, visibleIndex: number) => void;
  /** Focus a row by id after the list changed (delete/undo). */
  requestRowFocus: (rowId: string) => void;
  /** Focus the scroll container (table emptied by a delete). */
  requestContainerFocus: () => void;
  /** Set the anchor used by Shift-range selection (row click / undo). */
  setAnchor: (rowId: string | null) => void;
}

export function useGridKeyboard({
  visibleIds,
  scrollToIndex,
  onToggleSelection,
  onExtendSelection,
  onEditRow,
  containerRef,
}: UseGridKeyboardOptions): GridKeyboard {
  const [activeVisibleIndex, setActiveVisibleIndexState] = useState<number | null>(null);
  // The ref mirrors the state so key handlers read the CURRENT active row
  // synchronously, before React has re-rendered.
  const activeVisibleIndexRef = useRef<number | null>(null);
  const visibleIdsRef = useRef<string[]>(visibleIds);
  const anchorIdRef = useRef<string | null>(null);
  const pendingFocusIdRef = useRef<string | null>(null);

  visibleIdsRef.current = visibleIds;

  const setActiveVisibleIndex = useCallback((index: number | null) => {
    activeVisibleIndexRef.current = index;
    setActiveVisibleIndexState(index);
  }, []);

  const setAnchor = useCallback((rowId: string | null) => {
    anchorIdRef.current = rowId;
  }, []);

  const requestRowFocus = useCallback((rowId: string) => {
    pendingFocusIdRef.current = rowId;
  }, []);

  const requestContainerFocus = useCallback(() => {
    pendingFocusIdRef.current = CONTAINER_FOCUS;
  }, []);

  // Move keyboard focus to a visible row (scrolling the virtual window if
  // needed) and optionally extend selection from the anchor over the
  // visible slice. Focus lands once the row renders (pendingFocusIdRef).
  const focusVisibleRow = useCallback(
    (visibleIndex: number, extend = false) => {
      const rowId = visibleIdsRef.current[visibleIndex];
      if (!rowId) return;
      setActiveVisibleIndex(visibleIndex);
      if (extend && anchorIdRef.current) {
        const range = rangeIdsBetween(visibleIdsRef.current, anchorIdRef.current, rowId);
        if (range) onExtendSelection(range);
      } else {
        anchorIdRef.current = rowId;
      }
      scrollToIndex(visibleIndex);
      pendingFocusIdRef.current = rowId;
    },
    [onExtendSelection, scrollToIndex, setActiveVisibleIndex],
  );

  const onRowKeyDown = useCallback(
    (e: KeyboardEvent<HTMLElement>, visibleIndex: number) => {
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
      const ids = visibleIdsRef.current;
      const lastIndex = ids.length - 1;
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
        const id = ids[visibleIndex];
        if (id) {
          anchorIdRef.current = id;
          onToggleSelection(id);
        }
      } else if (e.key === "Enter") {
        e.preventDefault();
        onEditRow(currentTarget);
      }
    },
    [focusVisibleRow, onEditRow, onToggleSelection],
  );

  useEffect(() => {
    const pendingId = pendingFocusIdRef.current;
    if (!pendingId) return;
    if (pendingId === CONTAINER_FOCUS) {
      pendingFocusIdRef.current = null;
      containerRef.current?.focus({ preventScroll: true });
      return;
    }
    const target = Array.from(
      containerRef.current?.querySelectorAll<HTMLElement>("tr[data-row-id]") ?? [],
    ).find((el) => el.dataset.rowId === pendingId);
    if (target) {
      pendingFocusIdRef.current = null;
      const idx = visibleIds.findIndex((id) => id === pendingId);
      if (idx >= 0) setActiveVisibleIndex(idx);
      target.focus({ preventScroll: true });
    } else if (!visibleIds.includes(pendingId)) {
      // Pending row is filtered out / gone: land on the scroll region.
      pendingFocusIdRef.current = null;
      containerRef.current?.focus({ preventScroll: true });
    }
  }, [visibleIds, activeVisibleIndex, containerRef, setActiveVisibleIndex]);

  return {
    activeVisibleIndex,
    setActiveVisibleIndex,
    focusVisibleRow,
    onRowKeyDown,
    requestRowFocus,
    requestContainerFocus,
    setAnchor,
  };
}
