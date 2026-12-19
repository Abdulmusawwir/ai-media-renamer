// Typed API client for the AI Media Renamer FastAPI backend.
//
// Base URL: import.meta.env.VITE_API_BASE, defaulting to "" which means the
// requests are relative and resolved against the current origin. During `vite
// dev` the /api/* paths are proxied to the backend (see vite.config.ts), so the
// empty default "just works" against `uvicorn server.main:app --port 8000`.

import type { components } from "./schema";
import type { WsEvent } from "./wsEvents";

// Generated from the backend's OpenAPI schema (see frontend/openapi.json).
// After changing a server model: `python scripts/export_openapi.py` at the
// repo root, then `npm run gen:api` here.
export type BrowseResponse = components["schemas"]["BrowseResponse"];

const RAW_BASE = (import.meta.env.VITE_API_BASE ?? "").trim();
export const API_BASE = RAW_BASE === "" ? "" : RAW_BASE.replace(/\/$/, "");

// Resolves once the startup auth probe has finished (see main.tsx). Requests
// issued before that would otherwise race the token fetch and 401 against
// auth-protected routes. The probe itself opts out of waiting (it *is* the
// thing being awaited).
let _authReady: Promise<void> | null = null;

export function setAuthReady(probe: Promise<unknown>): void {
  _authReady = probe.then(
    () => undefined,
    () => undefined
  );
}

/** Bearer header for raw fetches that bypass the shared request helper. */
export function authHeaders(): Record<string, string> {
  return _cachedToken ? { Authorization: `Bearer ${_cachedToken}` } : {};
}

interface RequestOptions {
  /** Skip waiting for the startup auth probe (used by the probe itself). */
  skipAuthWait?: boolean;
  /** Internal: this request is already the one-shot 401 retry. */
  _retried?: boolean;
}

/**
 * Request failure that keeps the parsed response body. Model activation
 * returns `log_tail` alongside the error message, so the UI can show the
 * server log without a second request.
 */
export class ApiError extends Error {
  readonly status: number;
  readonly payload: unknown;

  constructor(message: string, status: number, payload: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

async function request<T = any>(
  method: string,
  path: string,
  body?: unknown,
  opts: RequestOptions = {}
): Promise<T> {
  const url = `${API_BASE}${path}`;
  if (!opts.skipAuthWait && !_cachedToken && _authReady) {
    await _authReady;
  }
  const headers: Record<string, string> = { ...authHeaders() };
  // Explicitly omit credentials (the app authenticates via bearer tokens, not
  // cookies). This keeps every request on the simple (non-credentialed) CORS
  // path, which is required for the permissive `Access-Control-Allow-Origin: *`
  // served by the backend to actually take effect on cross-origin loads.
  const init: RequestInit = { method, headers, credentials: "omit" };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch (e) {
    // Network-level failure (server down, wrong origin, CORS, mixed content).
    // Surface the URL so the failure is diagnosable from the UI toast.
    throw new Error(
      `API ${method} ${path} request failed (network): ${String(e)} [url=${url}]`
    );
  }
  if (!res.ok) {
    // One-shot token refresh on 401 (LAN tokens expire after 12h; the
    // cached token is otherwise only refreshed when a new WS run starts).
    if (res.status === 401 && !opts._retried && !_isDesktopToken && path !== "/api/auth/token") {
      const fresh = await getAnalysisToken(true);
      if (fresh) {
        return request<T>(method, path, body, { ...opts, _retried: true });
      }
    }
    let detail = `${res.status} ${res.statusText}`;
    let payload: unknown = null;
    try {
      const err = await res.json();
      payload = err;
      if (Array.isArray(err.detail)) {
        // FastAPI validation shape: [{type, loc, msg, input}]
        detail = err.detail
          .map((d: { loc?: unknown[]; msg?: string }) =>
            d && typeof d === "object"
              ? `${(d.loc ?? []).join(".")}: ${d.msg ?? JSON.stringify(d)}`
              : String(d),
          )
          .join("; ");
      } else {
        detail = err.detail || err.message || detail;
      }
    } catch {
      /* keep default detail */
    }
    throw new ApiError(`API ${method} ${path} failed: ${detail}`, res.status, payload);
  }
  // Some endpoints (CSV export) return text; callers handle parsing.
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return (await res.json()) as T;
  }
  return (await res.text()) as unknown as T;
}

// ---------------------------------------------------------------------------
// Domain types
// ---------------------------------------------------------------------------

export type Json = Record<string, unknown>;

export interface StagedAsset {
  original_path: string;
  /** mtime captured at analysis time; preview warns when it has changed. */
  source_mtime?: number | null;
  /** Server-assigned row identity for path-less (CSV-imported) assets. */
  asset_id?: string;
  original_name: string;
  staged_name: string;
  category: string;
  tags: string[];
  summary?: string;
  topic?: string;
  description?: string;
  base64_data?: string;
  audio_transcription?: string;
  commit_status?: string;
  committed_path?: string;
  commit_error?: string;
  /** Deterministic analysis warnings (colour mismatch, flat frame, ...). */
  review_reasons?: string[];
  // Client-only UI flag for bulk selection in the staging table.
  selected?: boolean;
}

export type EnvironmentResponse = components["schemas"]["EnvironmentResponse"];

export type ModelsResponse = components["schemas"]["ModelsResponse"];

// Generated SessionInfo: path, created and asset_count are the only fields
// the API sends (there is no legacy name/modified/size).
export type SessionInfo = components["schemas"]["SessionInfo"];

export type AnalysisRunState = components["schemas"]["RunState"];

// The envelope mirrors StagingResponse; `assets` stays the app's StagedAsset
// view because staged rows are open-ended engine dicts on the backend.
export type StagingList = Omit<components["schemas"]["StagingResponse"], "assets"> & {
  assets: StagedAsset[];
};

export type StagingSaveResponse = components["schemas"]["StagingSaveResponse"];

export type SessionsListResponse = components["schemas"]["SessionsListResponse"];

export type SessionLoadResponse = components["schemas"]["SessionLoadResponse"];

export interface BrowseEntry {
  name: string;
  path: string;
  kind: string;
  is_media?: boolean;
  size?: number;
}

// BrowseResponse is generated (see the alias at the top of this file). The
// hand-written BrowseEntry stays a structural view type so folder and file
// entries can share it where only name/path are read.

// ---------------------------------------------------------------------------
// REST endpoints
// ---------------------------------------------------------------------------

export function getHealth(): Promise<{ status: string; version: string; desktop: boolean }> {
  return request<{ status: string; version: string; desktop: boolean }>("GET", "/health");
}

export function getEnvironment(): Promise<EnvironmentResponse> {
  return request<EnvironmentResponse>("GET", "/api/environment");
}

export function getConfig(): Promise<Json> {
  return request<Json>("GET", "/api/config");
}

// NOTE: the backend route `PUT /api/config` accepts the patch object *wrapped* in
// a `patch` key (`{ patch: { ...partialConfig } }`), so we wrap it before sending.
export function putConfig(patch: Json): Promise<Json> {
  return request<Json>("PUT", "/api/config", { patch });
}

export function browseFolder(
  path?: string,
  opts?: { limit?: number; q?: string; offset?: number; recursive?: boolean },
): Promise<BrowseResponse> {
  const params = new URLSearchParams();
  if (path) params.set("path", path);
  if (opts?.limit !== undefined) params.set("limit", String(opts.limit));
  if (opts?.q) params.set("q", opts.q);
  if (opts?.offset !== undefined) params.set("offset", String(opts.offset));
  if (opts?.recursive) params.set("recursive", "true");
  const qs = params.toString();
  return request<BrowseResponse>("GET", qs ? `/api/browse?${qs}` : "/api/browse");
}

export type DiagnosticsResponse = components["schemas"]["DiagnosticsResponse"];

export function getDiagnostics(): Promise<DiagnosticsResponse> {
  return request<DiagnosticsResponse>("GET", "/api/diagnostics");
}

export function getThumbnail(path: string): Promise<{ path: string; base64_data: string }> {
  return request<{ path: string; base64_data: string }>("POST", "/api/assets/thumbnail", {
    path,
  });
}

export function getStaging(includeThumbs = false): Promise<StagingList> {
  const qs = includeThumbs ? "?include_thumbs=true" : "";
  return request<StagingList>("GET", `/api/staging${qs}`);
}

// PUT /api/staging expects the full list (array) as the body.
export function putStaging(rows: StagedAsset[]): Promise<StagingSaveResponse> {
  return request<StagingSaveResponse>("PUT", "/api/staging", rows);
}

/** What is left of an interrupted analysis run (null when there is none). */
export type AnalysisResumeSummary = components["schemas"]["AnalysisResumeSummary"];

export function getAnalysisResume(): Promise<AnalysisResumeSummary | null> {
  return request<AnalysisResumeSummary | null>("GET", "/api/analysis/resume");
}

export function discardAnalysisResume(): Promise<{ discarded: boolean }> {
  return request<{ discarded: boolean }>("POST", "/api/analysis/resume/discard");
}

export function bulkUpdateStaging(payload: {
  selected: string[];
  updates: Json;
}): Promise<{ applied: number }> {
  return request<{ applied: number }>("POST", "/api/staging/bulk", payload);
}

export async function exportStagingCsv(): Promise<string> {
  const text = await request<string>("GET", "/api/staging/export");
  return text;
}

export function importStagingCsv(
  csv: string
): Promise<{ imported: number; warnings: string[] }> {
  // Route accepts { csv: "..." } directly as the body.
  return request<{ imported: number; warnings: string[] }>(
    "POST",
    "/api/staging/import",
    { csv }
  );
}

export interface CommitPayload {
  assets?: StagedAsset[];
  target_dir?: string;
  sort_folders?: boolean;
  skip_rename?: boolean;
  skip_metadata?: boolean;
}

export type CommitAssetResult = components["schemas"]["CommitAssetResult"];

export type CommitResponse = components["schemas"]["CommitResponse"];

export type CommitPreviewEntry = components["schemas"]["CommitPreviewEntry"];

export type CommitPreviewResponse = components["schemas"]["CommitPreviewResponse"];

export type RollbackBatchSummary = components["schemas"]["RollbackBatchSummary"];

export type RollbackBatchesResponse = components["schemas"]["RollbackBatchesResponse"];

export type RollbackResponse = components["schemas"]["RollbackResponse"];

export function getRollbackBatches(): Promise<RollbackBatchesResponse> {
  return request<RollbackBatchesResponse>("GET", "/api/rollback/batches");
}

export function commit(payload: CommitPayload): Promise<CommitResponse> {
  return request<CommitResponse>("POST", "/api/commit", payload);
}

export function previewCommit(payload: CommitPayload): Promise<CommitPreviewResponse> {
  return request<CommitPreviewResponse>("POST", "/api/commit/preview", payload);
}

export function rollback(batchId?: string): Promise<RollbackResponse> {
  // The route accepts an optional body; send {batch_id} only when targeted.
  return request<RollbackResponse>(
    "POST",
    "/api/rollback",
    batchId ? { batch_id: batchId } : undefined,
  );
}

export function listSessions(): Promise<SessionsListResponse> {
  return request<SessionsListResponse>("GET", "/api/sessions");
}

export function saveSession(settings: Json = {}): Promise<{ saved: boolean; path: string }> {
  return request<{ saved: boolean; path: string }>("POST", "/api/sessions", {
    settings,
  });
}

export function loadSession(id: string): Promise<SessionLoadResponse> {
  return request<SessionLoadResponse>(
    "GET",
    `/api/sessions/${encodeURIComponent(id)}`
  );
}

export function deleteSession(id: string): Promise<{ deleted: string }> {
  return request<{ deleted: string }>(
    "DELETE",
    `/api/sessions/${encodeURIComponent(id)}`
  );
}

export function listModels(): Promise<ModelsResponse> {
  return request<ModelsResponse>("GET", "/api/models");
}

export function downloadModel(name: string): Promise<Json> {
  // Route accepts { model: "..." } or { name: "..." }.
  return request<Json>("POST", "/api/models/download", { model: name });
}

export type ModelDownloadStatus = components["schemas"]["ModelDownloadStatus"];

export function getModelDownloadStatus(name: string): Promise<ModelDownloadStatus> {
  return request<ModelDownloadStatus>(
    "GET",
    `/api/models/${encodeURIComponent(name)}/download-status`,
  );
}

// ---------------------------------------------------------------------------
// Local (bring-your-own) llama.cpp models
// ---------------------------------------------------------------------------

/** How well a GGUF is expected to fit on this machine. */
export type ModelFitLevel = "gpu" | "mixed" | "cpu" | "too_large" | "unknown";

/** Pre-load hardware estimate for one GGUF (VRAM/RAM split, context cost). */
export interface ModelFit {
  level: ModelFitLevel;
  message: string;
  /** Rough per-asset time, e.g. "~90 s per asset"; empty when unknown. */
  speed?: string;
  model_mb: number;
  mmproj_mb: number;
  kv_mb: number;
  required_mb: number;
  vram_mb: number;
  ram_mb: number;
}

/** GGUF header facts shown on a model row. */
export interface ModelMetadata {
  architecture: string;
  expert_count: number;
  expert_used_count: number;
  context_length: number;
}

/** One GGUF discovered in the local model directory. */
export interface InstalledModel {
  name: string;
  path: string;
  size_bytes: number;
  vision: boolean;
  mmproj: string | null;
  active: boolean;
  fit: ModelFit | null;
  metadata?: ModelMetadata | null;
}

/** A llama-server command line recovered from a launcher script on disk. */
export interface LauncherProfile {
  id: string;
  name: string;
  alias: string;
  source: string;
  source_name: string;
  model_path: string;
  mmproj_path: string | null;
  ctx: number | null;
  extra_args: string;
  server_exe: string;
  vision: boolean;
  available: boolean;
  warnings: string[];
  fit: ModelFit | null;
  metadata?: ModelMetadata | null;
}

/** The model llama-server is currently configured with. */
export interface ActiveLocalModel {
  name: string;
  path: string;
  mmproj: string | null;
  vision: boolean;
  alias: string;
}

export interface LocalModelServer {
  running: boolean;
  /** True when this backend started the server (as opposed to an external one). */
  owned: boolean;
  base_url: string;
  /** False when base_url points at another machine (hardware hints unknown). */
  local?: boolean;
}

export interface GpuInfo {
  name: string;
  vram_mb: number;
}

export interface HardwareInfo {
  gpus: GpuInfo[];
  vram_total_mb: number;
  ram_mb: number;
}

/** A llama-server binary found on this machine (or not). */
export interface LlamaCppBinary {
  found: boolean;
  path: string;
  source: string;
}

export interface InstalledModelsResponse {
  model_dir: string;
  models: InstalledModel[];
  profiles: LauncherProfile[];
  active: ActiveLocalModel | null;
  server: LocalModelServer;
  llamacpp: LlamaCppBinary;
  hardware: HardwareInfo;
}

/**
 * POST /api/models/activate: send a launcher profile id OR a GGUF path.
 * The server resolves a profile's model, mmproj, ctx, extra args and alias.
 */
export interface ActivateModelPayload {
  profile_id?: string;
  gguf_path?: string;
  mmproj_path?: string | null;
  alias?: string;
  ctx?: number | null;
  extra_args?: string | null;
  server_exe?: string | null;
  vision?: boolean | null;
}

export type ActivateState = "idle" | "running" | "done" | "error";

/** Background activation job snapshot: POST returns it, GET polls it. */
export interface ActivateModelStatus {
  state: ActivateState;
  message: string;
  model: string;
  vision: boolean;
  restarted: boolean;
  log_tail: string;
  started_at: number | null;
  finished_at: number | null;
  duration_ms: number | null;
}

export interface TestModelResponse {
  ok: boolean;
  model: string;
  json_valid: boolean;
  latency_ms: number | null;
  reply: string;
  error: string | null;
}

export function getInstalledModels(): Promise<InstalledModelsResponse> {
  return request<InstalledModelsResponse>("GET", "/api/models/installed");
}

export function activateModel(payload: ActivateModelPayload): Promise<ActivateModelStatus> {
  return request<ActivateModelStatus>("POST", "/api/models/activate", payload);
}

export function getActivateStatus(): Promise<ActivateModelStatus> {
  return request<ActivateModelStatus>("GET", "/api/models/activate-status");
}

export function testModel(): Promise<TestModelResponse> {
  return request<TestModelResponse>("POST", "/api/models/test");
}

export type SetupPlan = components["schemas"]["SetupPlanResponse"];

export interface SetupEvent {
  at: number;
  step?: number;
  label?: string;
  info?: string;
  progress?: number;
}

export interface SetupStatus {
  running: boolean;
  success: boolean | null;
  error: string | null;
  profile: string[];
  label: string;
  info: string;
  progress: number;
  events: SetupEvent[];
}

export function getSetupPlan(): Promise<SetupPlan> {
  return request<SetupPlan>("GET", "/api/setup/plan");
}

export function startSetup(profile: string[], skipModels = false): Promise<Json> {
  return request<Json>("POST", "/api/setup/start", { profile, skip_models: skipModels });
}

export function getSetupStatus(): Promise<SetupStatus> {
  return request<SetupStatus>("GET", "/api/setup/status");
}

export function cancelSetup(): Promise<Json> {
  return request<Json>("POST", "/api/setup/cancel", {});
}

// ---------------------------------------------------------------------------
// WebSocket: /api/analyze/stream
// ---------------------------------------------------------------------------

export interface AnalysisResume {
  run_id: string;
  after_seq: number;
}

export interface AnalysisParams {
  files: string[];
  profile?: string | null;
  settings?: Json;
  /** When set, reattach to an existing run instead of starting a new one. */
  resume?: AnalysisResume | null;
}

/** Known event names from the generated union (server/events.py), while the
 *  payload stays open-ended for the UI's incremental reads. */
export type AnalysisEventType = WsEvent["type"] | (string & {});

export interface AnalysisEvent {
  type: AnalysisEventType;
  [key: string]: unknown;
}

export interface WSHandlers {
  onEvent?: (type: AnalysisEventType, data: AnalysisEvent) => void;
  onOpen?: () => void;
  onClose?: () => void;
  onError?: (event: Event) => void;
}

export interface AnalysisWSController {
  cancel: () => void;
  close: () => void;
}

function wsBaseFor(path: string): string {
  if (!API_BASE) {
    // Relative path — browser resolves protocol/host from the page.
    return path;
  }
  const wsBase = API_BASE.replace(/^http/, "ws");
  return `${wsBase}${path}`;
}

let _cachedToken: string | null = null;
let _tokenFetchedAt = 0;
let _isDesktopToken = false;

export function setDesktopToken(token: string | null): void {
  _cachedToken = token;
  _tokenFetchedAt = Date.now();
  _isDesktopToken = Boolean(token);
}
// JWT lifetime is 12h; refresh a bit earlier to avoid sending an expired token.
const TOKEN_TTL_MS = 11 * 60 * 60 * 1000;

/**
 * Fetch a LAN auth token when the backend has auth enabled. Tokens are cached
 * in memory and reused until near expiry — they are never persisted to disk
 * (keeps the token out of the localStorage/XSS theft surface for a same-origin
 * local app). Returns null when auth is disabled or the endpoint is
 * unreachable, so callers can proceed unauthenticated in the default mode.
 */
export async function getAnalysisToken(force = false): Promise<string | null> {
  const now = Date.now();
  // Desktop shell tokens live for the process lifetime - never TTL-expire or
  // replace them via the LAN token endpoint (which 404s in desktop mode).
  if (_isDesktopToken) return _cachedToken;
  if (_cachedToken && !force && now - _tokenFetchedAt < TOKEN_TTL_MS) {
    return _cachedToken;
  }
  try {
    const res = await request<{ enabled: boolean; token?: string }>(
      "POST",
      "/api/auth/token",
      undefined,
      { skipAuthWait: true }
    );
    if (res.enabled && res.token) {
      _cachedToken = res.token;
      _tokenFetchedAt = now;
      return _cachedToken;
    }
    _cachedToken = null;
    return null;
  } catch {
    // Token endpoint unreachable — assume auth disabled / backend down.
    return null;
  }
}

export function connectAnalysisWS(
  params: AnalysisParams,
  handlers: WSHandlers,
  token?: string | null
): AnalysisWSController {
  const suffix = token ? `?token=${encodeURIComponent(token)}` : "";
  const ws = new WebSocket(wsBaseFor(`/api/analyze/stream${suffix}`));

  ws.onopen = () => {
    if (params.resume) {
      ws.send(
        JSON.stringify({
          action: "resume",
          run_id: params.resume.run_id,
          after_seq: params.resume.after_seq,
        })
      );
    } else {
      ws.send(
        JSON.stringify({
          files: params.files,
          profile: params.profile ?? null,
          settings: params.settings ?? {},
        })
      );
    }
    handlers.onOpen?.();
  };

  ws.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data) as AnalysisEvent;
      handlers.onEvent?.(data.type, data);
    } catch {
      handlers.onEvent?.("error", { type: "error", detail: "failed to parse server message" });
    }
  };

  ws.onerror = (e) => handlers.onError?.(e);
  ws.onclose = () => handlers.onClose?.();

  return {
    cancel: () => {
      try {
        ws.send(JSON.stringify({ action: "cancel" }));
      } catch {
        /* socket may already be closed */
      }
    },
    close: () => ws.close(),
  };
}
