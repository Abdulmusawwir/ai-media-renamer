import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  activateModel,
  bulkUpdateStaging,
  commit,
  deleteSession,
  downloadModel,
  exportStagingCsv,
  getActivateStatus,
  getAnalysisResume,
  getConfig,
  getEnvironment,
  getInstalledModels,
  getStaging,
  importStagingCsv,
  listModels,
  listSessions,
  loadSession,
  putConfig,
  putStaging,
  rollback,
  saveSession,
  testModel,
  type ActivateModelPayload,
  type ActivateModelStatus,
  type AnalysisResumeSummary,
  type CommitPayload,
  type InstalledModelsResponse,
  type Json,
  type ModelsResponse,
  type SessionInfo,
  type StagedAsset,
} from "../api/client";

export function useEnvironment() {
  return useQuery({
    queryKey: ["environment"],
    queryFn: getEnvironment,
  });
}

export function useConfig() {
  return useQuery({
    queryKey: ["config"],
    queryFn: getConfig,
  });
}

export function useModels() {
  return useQuery<ModelsResponse>({
    queryKey: ["models"],
    queryFn: listModels,
  });
}

export function useInstalledModels() {
  return useQuery<InstalledModelsResponse>({
    queryKey: ["models", "installed"],
    queryFn: getInstalledModels,
  });
}

export function useActivateModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: ActivateModelPayload) => activateModel(payload),
    onSuccess: (status) => {
      // The POST starts a background job and returns its snapshot: show it at
      // once so the banner appears, then let useActivateStatus poll. The
      // installed list only changes once the job ends, so it is not
      // invalidated here.
      qc.setQueryData(["models", "activate-status"], status);
    },
  });
}

export function useActivateStatus() {
  return useQuery<ActivateModelStatus>({
    queryKey: ["models", "activate-status"],
    queryFn: getActivateStatus,
    // Poll while a load is in flight; a settled job never changes again.
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 1000 : false,
    staleTime: 0,
  });
}

export function useTestModel() {
  return useMutation({
    mutationFn: () => testModel(),
  });
}

export function useSessions() {
  return useQuery<{ sessions: SessionInfo[] }>({
    queryKey: ["sessions"],
    queryFn: listSessions,
  });
}

/**
 * An interrupted run's remaining queue. Disabled while a run is active (the
 * server hides the journal then anyway); `staleTime: 0` keeps a fresh read
 * after a run ends so a completed batch never shows a stale banner.
 */
export function useAnalysisResume(enabled = true) {
  return useQuery<AnalysisResumeSummary | null>({
    queryKey: ["analysis", "resume"],
    queryFn: getAnalysisResume,
    enabled,
    staleTime: 0,
  });
}

export function useStaging(includeThumbs = false) {
  return useQuery({
    // Distinct cache entry for the thumbnail-bearing variant: only the
    // Staging page requests those (hover previews); every other consumer
    // gets the slim payload.
    queryKey: ["staging", includeThumbs ? "thumbs" : "plain"],
    queryFn: () => getStaging(includeThumbs),
  });
}

export function usePutConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: Json) => putConfig(patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["config"] });
    },
  });
}

export function useBulkUpdateStaging() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { selected: string[]; updates: Json }) =>
      bulkUpdateStaging(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staging"] });
    },
  });
}

export function useImportStagingCsv() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (csv: string) => importStagingCsv(csv),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staging"] });
    },
  });
}

export function useSaveStaging() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (rows: StagedAsset[]) => putStaging(rows),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staging"] });
    },
  });
}

export function useCommit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: CommitPayload) => commit(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staging"] });
    },
  });
}

export function useRollback() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (batchId?: string) => rollback(batchId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staging"] });
    },
  });
}

export function useSaveSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (settings: Json) => saveSession(settings),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sessions"] });
    },
  });
}

export function useDeleteSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => deleteSession(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["sessions"] });
    },
  });
}

export function useLoadSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => loadSession(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staging"] });
    },
  });
}

export function useDownloadModel() {
  return useMutation({
    mutationFn: (name: string) => downloadModel(name),
  });
}

export function downloadStagingCsv(): Promise<void> {
  return exportStagingCsv().then((csv) => {
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "staging.csv";
    a.click();
    URL.revokeObjectURL(url);
  });
}

export type { StagedAsset };
