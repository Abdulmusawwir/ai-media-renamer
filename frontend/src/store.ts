import { create } from "zustand";
import type {
  EnvironmentResponse,
  Json,
  StagedAsset,
} from "./api/client";

export interface AnalysisSettings {
  case_style: string;
  max_chars: number;
  language: string;
  sort_folders: boolean;
  skip_rename: boolean;
  skip_metadata: boolean;
}

export const DEFAULT_ANALYSIS_SETTINGS: AnalysisSettings = {
  case_style: "title_case",
  max_chars: 0,
  language: "en",
  sort_folders: true,
  skip_rename: false,
  skip_metadata: false,
};

const SETTINGS_STORAGE_KEY = "amr:analysis-settings";

/** Persisted analysis settings survive restarts (per-shell localStorage). */
function loadPersistedSettings(): AnalysisSettings {
  try {
    if (typeof localStorage === "undefined") return { ...DEFAULT_ANALYSIS_SETTINGS };
    const raw = localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_ANALYSIS_SETTINGS };
    return { ...DEFAULT_ANALYSIS_SETTINGS, ...(JSON.parse(raw) as Partial<AnalysisSettings>) };
  } catch {
    return { ...DEFAULT_ANALYSIS_SETTINGS };
  }
}

function persistSettings(settings: AnalysisSettings): void {
  try {
    localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(settings));
  } catch {
    /* storage unavailable (private mode / tests): settings stay in memory */
  }
}

export type ToastKind = "success" | "error" | "info";

export interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
}

export interface WsProgress {
  running: boolean;
  processed: number;
  total: number;
  log: string[];
  status: string;
}

interface AppState {
  environment: EnvironmentResponse | null;
  config: Json | null;
  categories: string[];
  staged: StagedAsset[];
  stagingSelection: Record<string, boolean>;
  incomingPaths: string[];
  analysisSettings: AnalysisSettings;
  toasts: ToastItem[];
  wsProgress: WsProgress;

  setEnvironment: (e: EnvironmentResponse | null) => void;
  setConfig: (c: Json | null) => void;
  setCategories: (cats: string[]) => void;
  setStaged: (s: StagedAsset[]) => void;
  setStagingSelection: (
    next: Record<string, boolean> | ((prev: Record<string, boolean>) => Record<string, boolean>),
  ) => void;
  pushIncomingPaths: (paths: string[]) => void;
  clearIncomingPaths: () => void;
  pendingUpdateCheck: boolean;
  setPendingUpdateCheck: (v: boolean) => void;
  setAnalysisSettings: (s: Partial<AnalysisSettings>) => void;
  pushToast: (kind: ToastKind, message: string) => void;
  dismissToast: (id: number) => void;
  setWsProgress: (p: WsProgress) => void;
}

let toastSeq = 0;

/** Toast stewardship (DESIGN.md rule 8): cap the stack (oldest non-error
 *  dropped first, so unread errors survive a burst), and auto-dismiss
 *  success/info notifications. Errors stay until dismissed — they often
 *  carry diagnostics the user must read (e.g. the folder-picker probe). */
export const MAX_TOASTS = 5;
const TOAST_AUTO_DISMISS_MS: Partial<Record<ToastKind, number>> = {
  success: 5000,
  info: 5000,
};

export const useStore = create<AppState>((set, get) => ({
  environment: null,
  config: null,
  categories: [],
  staged: [],
  stagingSelection: {},
  incomingPaths: [],
  pendingUpdateCheck: false,
  analysisSettings: loadPersistedSettings(),
  toasts: [],
  wsProgress: { running: false, processed: 0, total: 0, log: [], status: "" },

  setEnvironment: (environment) => set({ environment }),
  setConfig: (config) =>
    set({
      config,
      categories: Array.isArray((config?.allowed_categories as unknown[]) ?? [])
        ? (config?.allowed_categories as string[])
        : [],
    }),
  setCategories: (categories) => set({ categories }),
  setStaged: (staged) => set({ staged }),
  setStagingSelection: (next) =>
    set((state) => ({
      stagingSelection: typeof next === "function" ? next(state.stagingSelection) : next,
    })),
  pushIncomingPaths: (paths) =>
    set((state) => ({
      incomingPaths: Array.from(new Set([...state.incomingPaths, ...paths])),
    })),
  clearIncomingPaths: () => set({ incomingPaths: [] }),
  setPendingUpdateCheck: (pendingUpdateCheck) => set({ pendingUpdateCheck }),
  setAnalysisSettings: (s) =>
    set((state) => {
      const next = { ...state.analysisSettings, ...s };
      persistSettings(next);
      return { analysisSettings: next };
    }),
  pushToast: (kind, message) => {
    const id = ++toastSeq;
    set((state) => {
      const next = [...state.toasts, { id, kind, message }];
      // Cap the stack without evicting unread errors: drop the oldest
      // non-error first; only if every retained toast is an error does
      // the oldest error go.
      while (next.length > MAX_TOASTS) {
        const idx = next.findIndex((t) => t.kind !== "error");
        next.splice(idx === -1 ? 0 : idx, 1);
      }
      return { toasts: next };
    });
    const timeout = TOAST_AUTO_DISMISS_MS[kind];
    if (timeout !== undefined) {
      globalThis.setTimeout(() => get().dismissToast(id), timeout);
    }
  },
  dismissToast: (id) =>
    set((state) => ({ toasts: state.toasts.filter((t) => t.id !== id) })),
  setWsProgress: (wsProgress) => set({ wsProgress }),
}));

export function useToast() {
  const pushToast = useStore((s) => s.pushToast);
  return {
    success: (m: string) => pushToast("success", m),
    error: (m: string) => pushToast("error", m),
    info: (m: string) => pushToast("info", m),
  };
}
