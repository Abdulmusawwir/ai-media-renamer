import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Download, Cpu, Boxes, FlaskConical, HardDrive, Play } from "lucide-react";
import {
  useEnvironment,
  useModels,
  useDownloadModel,
  useInstalledModels,
  useActivateModel,
  useActivateStatus,
  useTestModel,
} from "../hooks/api";
import { useToast } from "../store";
import { Skeleton, SkeletonRows, Spinner } from "../components/Skeleton";
import { Tooltip } from "../components/Tooltip";
import {
  ApiError,
  getModelDownloadStatus,
  type ActivateModelPayload,
  type LauncherProfile,
  type LocalModelServer,
  type ModelDownloadStatus,
  type ModelFit,
  type ModelFitLevel,
  type ModelMetadata,
  type TestModelResponse,
} from "../api/client";
import { InlineError } from "../ui/InlineError";
import { ProgressBar } from "../ui/ProgressBar";
import { EmptyState } from "../ui/EmptyState";
import { SmallButton } from "../ui/SmallButton";
import { middleTruncate } from "../utils/middleTruncate";
import {
  TABLE_CLASS,
  TABLE_HEAD_CLASS,
  TABLE_HEAD_RIGHT_CLASS,
  TABLE_HEAD_ROW_CLASS,
  TABLE_SHELL_CLASS,
} from "../ui/table";

const fmtMB = (n: number) => `${(n / 1048576).toFixed(1)} MB`;

const fmtSize = (bytes: number) => {
  if (!Number.isFinite(bytes) || bytes <= 0) return "—";
  if (bytes >= 1073741824) return `${(bytes / 1073741824).toFixed(2)} GB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
};

/** Megabytes as a short human size (hardware line, fit estimates). */
const gb = (mb: number) => {
  if (!Number.isFinite(mb) || mb <= 0) return "0 GB";
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`;
};

const BADGE_CLASS = "rounded-full border px-2 py-0.5 text-[10px] font-semibold";

function VisionBadge() {
  return (
    <span className={`${BADGE_CLASS} border-accent/30 bg-accent/10 text-accent`}>
      Vision
    </span>
  );
}

function ActiveBadge() {
  return (
    <span className={`${BADGE_CLASS} border-ok/30 bg-ok/10 text-ok`}>
      Active
    </span>
  );
}

function RecommendedBadge() {
  return (
    <span className={`${BADGE_CLASS} border-ok/30 bg-ok/10 text-ok`}>
      Recommended for your PC
    </span>
  );
}

function ServerStatus({ server }: { server: LocalModelServer }) {
  if (!server.running) {
    return (
      <span className={`${BADGE_CLASS} border-border bg-bg text-text-dim`}>
        Not running
      </span>
    );
  }
  if (server.owned) {
    return (
      <span className="flex flex-wrap items-center gap-1.5">
        <span className={`${BADGE_CLASS} border-ok/30 bg-ok/10 text-ok`}>
          Running (started by this app)
        </span>
        {server.base_url && (
          <span className="text-[10px] text-text-dim">{server.base_url}</span>
        )}
      </span>
    );
  }
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span className={`${BADGE_CLASS} border-warn/30 bg-warn/10 text-warn`}>
        External server
      </span>
      <span className="text-[11px] text-warn">
        Started outside the app - this app cannot restart or unload it.
      </span>
      {server.base_url && (
        <span className="text-[10px] text-text-dim">{server.base_url}</span>
      )}
    </span>
  );
}

interface LocalModelForm {
  ggufPath: string;
  mmprojPath: string;
  alias: string;
  ctx: string;
  extraArgs: string;
  serverExe: string;
}

const EMPTY_FORM: LocalModelForm = {
  ggufPath: "",
  mmprojPath: "",
  alias: "",
  ctx: "",
  extraArgs: "",
  serverExe: "",
};

/** Pull the human message and server log tail out of a failed activation. */
function activationFailure(err: unknown): { message: string; logTail: string } {
  if (err instanceof ApiError) {
    const body = (err.payload ?? {}) as Record<string, unknown>;
    const nested =
      body.detail && typeof body.detail === "object" && !Array.isArray(body.detail)
        ? (body.detail as Record<string, unknown>)
        : {};
    const message =
      (typeof body.message === "string" && body.message) ||
      (typeof body.detail === "string" && body.detail) ||
      (typeof nested.message === "string" && nested.message) ||
      err.message;
    const logTail =
      (typeof body.log_tail === "string" && body.log_tail) ||
      (typeof nested.log_tail === "string" && nested.log_tail) ||
      "";
    return { message, logTail };
  }
  return { message: err instanceof Error ? err.message : String(err), logTail: "" };
}

const FIT_BADGE: Record<string, { label: string; tone: string }> = {
  gpu: { label: "Fits in VRAM", tone: "border-ok/30 bg-ok/10 text-ok" },
  mixed: { label: "GPU + RAM", tone: "border-warn/30 bg-warn/10 text-warn" },
  cpu: { label: "CPU only", tone: "border-warn/30 bg-warn/10 text-warn" },
  too_large: {
    label: "Too large",
    tone: "border-danger/30 bg-danger/10 text-danger",
  },
};

/** Hardware fit estimate badge with its explanation underneath. */
function FitBadge({ fit }: { fit: ModelFit | null }) {
  if (!fit) return <span className="text-xs text-text-dim">-</span>;
  const badge = FIT_BADGE[fit.level] ?? {
    label: "-",
    tone: "border-border bg-bg text-text-dim",
  };
  return (
    <div title={fit.message}>
      <span className={`${BADGE_CLASS} ${badge.tone}`}>{badge.label}</span>
      {fit.speed && (
        <div
          className="mt-0.5 text-[10px] font-medium text-text"
          title="Rough estimate for this machine - a faster GPU finishes sooner, a CPU-only setup takes longer."
        >
          Estimated {fit.speed}
        </div>
      )}
      <div className="mt-0.5 text-[10px] text-text-dim">{fit.message}</div>
    </div>
  );
}

interface LauncherProfileGroup {
  key: string;
  label: string;
  profiles: LauncherProfile[];
}

/**
 * One row per model file: the same GGUF often appears in several launcher
 * scripts (a 64K coding mode, a 32K vision mode...). Windows paths are
 * case-insensitive, so group on the lower-cased path.
 */
function groupLauncherProfiles(profiles: LauncherProfile[]): LauncherProfileGroup[] {
  const groups: LauncherProfileGroup[] = [];
  const byPath = new Map<string, LauncherProfileGroup>();
  for (const profile of profiles) {
    const key = (profile.model_path || profile.id).toLowerCase();
    let group = byPath.get(key);
    if (!group) {
      group = {
        key,
        label: profile.alias || profile.name || profile.model_path,
        profiles: [],
      };
      byPath.set(key, group);
      groups.push(group);
    }
    group.profiles.push(profile);
  }
  return groups;
}

/** Best hardware fit first: gpu, mixed, cpu, too_large, unknown. */
const FIT_ORDER: ModelFitLevel[] = ["gpu", "mixed", "cpu", "too_large", "unknown"];

function fitRank(level: ModelFitLevel | null | undefined): number {
  const index = level ? FIT_ORDER.indexOf(level) : -1;
  return index === -1 ? FIT_ORDER.length - 1 : index;
}

/** Stable sort by fit: entries of the same level keep their input order. */
function sortByFit<T>(
  items: T[],
  level: (item: T) => ModelFitLevel | null | undefined
): T[] {
  return items
    .map((item, index) => ({ item, index, rank: fitRank(level(item)) }))
    .sort((a, b) => a.rank - b.rank || a.index - b.index)
    .map(({ item }) => item);
}

/**
 * A group is as good as its best variant: the same GGUF at a smaller context
 * may fit while a larger one does not.
 */
function groupFitLevel(group: LauncherProfileGroup): ModelFitLevel {
  let best: ModelFitLevel = "unknown";
  for (const profile of group.profiles) {
    const level = profile.fit?.level;
    if (level && fitRank(level) < fitRank(best)) best = level;
  }
  return best;
}

/** Only a model expected to run well on this machine is worth recommending. */
function isRecommended(level: ModelFitLevel | null | undefined): boolean {
  return fitRank(level) <= fitRank("mixed");
}

/** Label a variant by what actually differs: context, vision, source script. */
function variantLabel(profile: LauncherProfile): string {
  const parts = [
    profile.ctx ? `${Math.round(profile.ctx / 1024)}K` : "default context",
  ];
  if (profile.vision) parts.push("vision");
  if (profile.source_name) parts.push(profile.source_name);
  return parts.join(" · ");
}

/**
 * One compact line from the GGUF header: architecture, MoE experts and the
 * context length the model was trained for. Empty when the header is unreadable.
 */
function modelMetadataLine(metadata: ModelMetadata | null | undefined): string {
  if (!metadata) return "";
  const parts: string[] = [];
  if (metadata.architecture) parts.push(metadata.architecture);
  if (metadata.expert_count > 0) {
    parts.push(
      metadata.expert_used_count > 0 &&
        metadata.expert_used_count < metadata.expert_count
        ? `${metadata.expert_used_count}/${metadata.expert_count} experts`
        : `${metadata.expert_count} experts`
    );
  }
  if (metadata.context_length > 0) {
    parts.push(`${Math.round(metadata.context_length / 1024)}K max context`);
  }
  return parts.join(" · ");
}

function LocalAISection() {
  const toast = useToast();
  const installed = useInstalledModels();
  const environment = useEnvironment();
  const activate = useActivateModel();
  const status = useActivateStatus();
  const testModel = useTestModel();

  const data = installed.data;
  const running = status.data?.state === "running";
  const busy = activate.isPending || running;
  const availableProfiles = (data?.profiles ?? []).filter((p) => p.available);
  const profileGroups = sortByFit(
    groupLauncherProfiles(availableProfiles),
    groupFitLevel
  );
  const sortedModels = sortByFit(data?.models ?? [], (m) => m.fit?.level);
  const hasChoices =
    availableProfiles.length > 0 || (data?.models.length ?? 0) > 0;
  // A server this app did not start cannot be restarted or unloaded by it;
  // and one on another machine says nothing about this machine's hardware.
  const externalServer = !!data && data.server.running && !data.server.owned;
  const remoteServer = !!data && data.server.local === false;

  const [form, setForm] = useState<LocalModelForm>(EMPTY_FORM);
  const [formVision, setFormVision] = useState(false);
  const [variantChoice, setVariantChoice] = useState<Record<string, string>>({});
  const [visionOverrides, setVisionOverrides] = useState<Record<string, boolean>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [activateError, setActivateError] = useState<{
    message: string;
    logTail: string;
  } | null>(null);
  const [testResult, setTestResult] = useState<TestModelResponse | null>(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  // Tick once a second while a load runs so the elapsed counter moves.
  useEffect(() => {
    if (!running) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  // Toast once when the background job settles (running -> done/error).
  const previousState = useRef<string | null>(null);
  useEffect(() => {
    const current = status.data?.state ?? null;
    const previous = previousState.current;
    previousState.current = current;
    if (previous !== "running") return;
    if (current === "done") {
      toast.success(status.data?.message || "Model loaded.");
      void installed.refetch();
      void environment.refetch();
    } else if (current === "error") {
      toast.error(status.data?.message || "Could not load that model.");
    }
  }, [status.data, toast, installed, environment]);

  const elapsedSeconds =
    running && status.data?.started_at
      ? Math.max(0, Math.round(now / 1000 - status.data.started_at))
      : null;

  const setField = (key: keyof LocalModelForm, value: string) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const runActivate = async (payload: ActivateModelPayload) => {
    setActivateError(null);
    if (externalServer) {
      // Explain instead of letting the backend configure a model it cannot
      // load (it would roll the change back after failing to restart).
      setActivateError({
        message:
          "An external llama-server is running (started outside the app). Restart it yourself to load a different model.",
        logTail: "",
      });
      return;
    }
    try {
      await activate.mutateAsync(payload);
    } catch (err) {
      setActivateError(activationFailure(err));
    }
  };

  const onActivateFile = async () => {
    const gguf = form.ggufPath.trim();
    if (!gguf) {
      setFormError("A GGUF file path is required.");
      return;
    }
    const ctx = form.ctx.trim() ? Number(form.ctx) : null;
    if (ctx !== null && (!Number.isFinite(ctx) || ctx <= 0)) {
      setFormError("Context size must be a positive number.");
      return;
    }
    const payload: ActivateModelPayload = { gguf_path: gguf };
    if (form.mmprojPath.trim()) payload.mmproj_path = form.mmprojPath.trim();
    if (form.alias.trim()) payload.alias = form.alias.trim();
    if (ctx !== null) payload.ctx = ctx;
    if (form.extraArgs.trim()) payload.extra_args = form.extraArgs.trim();
    if (form.serverExe.trim()) payload.server_exe = form.serverExe.trim();
    if (formVision) payload.vision = true;

    setFormError(null);
    await runActivate(payload);
  };

  const onTest = async () => {
    setTestResult(null);
    setTestError(null);
    try {
      setTestResult(await testModel.mutateAsync());
    } catch (err) {
      setTestError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <section className="ui-surface space-y-3" aria-label="Local AI">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-medium text-text-dim">
          <Cpu size={14} /> Local AI
        </div>
        {installed.data && <ServerStatus server={installed.data.server} />}
      </div>

      {installed.isLoading && <SkeletonRows rows={2} />}
      {installed.isError && (
        <InlineError
          message={<>Failed to load local models: {String(installed.error)}</>}
          onRetry={() => {
            void installed.refetch();
          }}
          busy={installed.isFetching}
        />
      )}

      {data && (
        <>
          <div className="space-y-1 text-[11px] text-text-dim">
            {remoteServer ? (
              <div>
                Remote server - hardware unknown. VRAM and speed hints only
                apply to a server on this machine.
              </div>
            ) : (
              <div>
                {data.hardware.gpus.length
                  ? data.hardware.gpus
                      .map((g) => `${g.name} (${gb(g.vram_mb)})`)
                      .join(" + ")
                  : "No NVIDIA GPU detected"}{" "}
                - {gb(data.hardware.ram_mb)} RAM
              </div>
            )}
            {!data.llamacpp.found && (
              <div>
                No llama-server found yet - the app will download its bundled
                one or you can point at it under Advanced.
              </div>
            )}
            {externalServer && (
              <div>
                Fit and time estimates are for the model files on disk - an
                external server may be running something else.
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {data.active ? (
              <>
                <span className="text-sm">
                  <span className="text-text-dim">Active:</span>{" "}
                  <span className="font-medium">
                    {data.active.alias || data.active.name}
                  </span>
                </span>
                {data.active.vision && <VisionBadge />}
                <span className="text-xs text-text-dim" title={data.active.path}>
                  {middleTruncate(data.active.path, 70)}
                </span>
                <SmallButton
                  type="button"
                  onClick={() => {
                    void onTest();
                  }}
                  disabled={testModel.isPending}
                >
                  {testModel.isPending ? (
                    <Spinner size={13} />
                  ) : (
                    <FlaskConical size={13} />
                  )}
                  {testModel.isPending ? "Testing…" : "Test model"}
                </SmallButton>
              </>
            ) : (
              <span className="text-xs text-text-dim">
                No model is active yet. Pick one below.
              </span>
            )}
          </div>

          {testError && <InlineError message={testError} />}
          {testResult && (
            <div className="space-y-1">
              {testResult.ok ? (
                <div
                  className={`text-xs font-medium ${
                    testResult.json_valid ? "text-ok" : "text-warn"
                  }`}
                >
                  OK · {testResult.model || "model"} ·{" "}
                  {testResult.json_valid ? "valid JSON" : "invalid JSON"} ·{" "}
                  {testResult.latency_ms !== null
                    ? `${testResult.latency_ms} ms`
                    : "no latency reported"}
                </div>
              ) : (
                <InlineError
                  message={
                    testResult.error || testResult.reply || "Model test failed."
                  }
                />
              )}
              {testResult.reply && (
                <details className="rounded-md border border-border bg-bg p-2">
                  <summary className="cursor-pointer text-xs text-text-dim">
                    Model reply
                  </summary>
                  <pre className="mt-2 max-h-32 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-text-dim">
                    {testResult.reply}
                  </pre>
                </details>
              )}
            </div>
          )}

          {running && (
            <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-bg px-2 py-1.5 text-xs">
              <Spinner size={13} />
              <span className="font-medium">
                Loading {status.data?.model || "the model"}…
              </span>
              <span className="text-text-dim">
                Large models can take a minute or more.
              </span>
              {elapsedSeconds !== null && (
                <span className="text-text-dim">· {elapsedSeconds}s</span>
              )}
            </div>
          )}
          {status.data?.state === "error" && (
            <div className="space-y-2">
              <InlineError
                message={status.data.message || "Could not load that model."}
              />
              {status.data.log_tail && (
                <details className="rounded-md border border-border bg-bg p-2">
                  <summary className="cursor-pointer text-xs text-text-dim">
                    Server log
                  </summary>
                  <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-text-dim">
                    {status.data.log_tail}
                  </pre>
                </details>
              )}
            </div>
          )}
          {activateError && (
            <div className="space-y-2">
              <InlineError message={activateError.message} />
              {activateError.logTail && (
                <details className="rounded-md border border-border bg-bg p-2">
                  <summary className="cursor-pointer text-xs text-text-dim">
                    llama-server log tail
                  </summary>
                  <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-text-dim">
                    {activateError.logTail}
                  </pre>
                </details>
              )}
            </div>
          )}

          <div className="space-y-2 border-t border-border pt-3">
            <div>
              <div className="text-xs font-medium text-text-dim">
                Use a model you already have
              </div>
              <div className="text-[11px] text-text-dim">
                Nothing is downloaded. Your app restarts the local AI server
                with the chosen model.
              </div>
            </div>

            {profileGroups.map((group, index) => {
              const selected =
                group.profiles.find((p) => p.id === variantChoice[group.key]) ??
                group.profiles[0];
              const hasVisionOverride = selected.id in visionOverrides;
              const vision = hasVisionOverride
                ? visionOverrides[selected.id]
                : selected.vision;
              const setVision = (checked: boolean) =>
                setVisionOverrides((prev) => {
                  const next = { ...prev };
                  // Only carry a real change: the default stays implicit.
                  if (checked === selected.vision) delete next[selected.id];
                  else next[selected.id] = checked;
                  return next;
                });
              return (
                <div
                  key={group.key}
                  className="flex flex-wrap items-start justify-between gap-2 rounded-md border border-border bg-bg px-2 py-1.5"
                >
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="font-semibold" title={selected.model_path}>
                        {group.label}
                      </span>
                      {selected.vision && <VisionBadge />}
                      {index === 0 && isRecommended(groupFitLevel(group)) && (
                        <RecommendedBadge />
                      )}
                    </div>
                    {modelMetadataLine(selected.metadata) && (
                      <div className="text-[10px] text-text-dim">
                        {modelMetadataLine(selected.metadata)}
                      </div>
                    )}
                    {group.profiles.length > 1 ? (
                      <select
                        aria-label={`Variant for ${group.label}`}
                        title={selected.source}
                        className="max-w-full rounded-md border border-border bg-bg px-1.5 py-1 text-xs text-text"
                        value={selected.id}
                        onChange={(e) =>
                          setVariantChoice((prev) => ({
                            ...prev,
                            [group.key]: e.target.value,
                          }))
                        }
                        disabled={busy}
                      >
                        {group.profiles.map((p) => (
                          <option key={p.id} value={p.id}>
                            {variantLabel(p)}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <div
                        className="text-[11px] text-text-dim"
                        title={selected.source}
                      >
                        {selected.source_name} ·{" "}
                        {selected.ctx
                          ? `${Math.round(selected.ctx / 1024)}K context`
                          : "default context"}
                      </div>
                    )}
                    <label className="flex items-center gap-1.5 text-xs">
                      <input
                        type="checkbox"
                        checked={vision}
                        onChange={(e) => setVision(e.target.checked)}
                        disabled={busy}
                      />
                      <span className="text-text-dim">Reads images (vision)</span>
                    </label>
                    <div className="text-[10px] text-text-dim">
                      Only tick this when the model really reads images - analysis
                      fails otherwise with a clear message.
                    </div>
                    {selected.warnings.map((warning) => (
                      <div key={warning} className="text-[11px] text-warn">
                        {warning}
                      </div>
                    ))}
                    {!remoteServer && (
                      <div className="mt-1">
                        <FitBadge fit={selected.fit} />
                      </div>
                    )}
                  </div>
                  <SmallButton
                    type="button"
                    variant="primary"
                    aria-label={`Use ${group.label}`}
                    onClick={() => {
                      const payload: ActivateModelPayload = {
                        profile_id: selected.id,
                      };
                      if (hasVisionOverride) payload.vision = vision;
                      void runActivate(payload);
                    }}
                    disabled={busy}
                  >
                    Use
                  </SmallButton>
                </div>
              );
            })}

            {sortedModels.length > 0 && (
              <div>
                <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
                  <span className="text-xs font-medium text-text-dim">
                    Discovered models
                  </span>
                  <span
                    className="text-[10px] text-text-dim"
                    title={data.model_dir}
                  >
                    {middleTruncate(data.model_dir, 70)}
                  </span>
                </div>
                <div className={TABLE_SHELL_CLASS}>
                  <table className={TABLE_CLASS}>
                    <thead>
                      <tr className={TABLE_HEAD_ROW_CLASS}>
                        <th className={TABLE_HEAD_CLASS}>Model</th>
                        <th className={TABLE_HEAD_CLASS}>Size</th>
                        <th className={TABLE_HEAD_CLASS}>Vision</th>
                        <th className={TABLE_HEAD_CLASS}>Fit</th>
                        <th className={TABLE_HEAD_RIGHT_CLASS}>Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sortedModels.map((m, index) => (
                        <tr key={m.path} className="border-b border-border/60">
                          <td className="px-3 py-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-medium" title={m.path}>
                                {m.name}
                              </span>
                              {m.active && <ActiveBadge />}
                              {index === 0 && isRecommended(m.fit?.level) && (
                                <RecommendedBadge />
                              )}
                            </div>
                            <div
                              className="text-[10px] text-text-dim"
                              title={m.path}
                            >
                              {middleTruncate(m.path, 80)}
                            </div>
                            {modelMetadataLine(m.metadata) && (
                              <div className="text-[10px] text-text-dim">
                                {modelMetadataLine(m.metadata)}
                              </div>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-3 py-1.5 text-xs">
                            {fmtSize(m.size_bytes)}
                          </td>
                          <td className="px-3 py-1.5">
                            {m.vision ? (
                              <VisionBadge />
                            ) : (
                              <span className="text-xs text-text-dim">
                                Text only
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-1.5">
                            <FitBadge fit={m.fit} />
                          </td>
                          <td className="px-3 py-1.5 text-right">
                            <SmallButton
                              type="button"
                              aria-label={`Use ${m.name}`}
                              onClick={() => {
                                void runActivate({
                                  gguf_path: m.path,
                                  mmproj_path: m.mmproj,
                                  alias: m.name,
                                  vision: m.vision,
                                });
                              }}
                              disabled={busy || m.active}
                            >
                              Use
                            </SmallButton>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {!hasChoices && (
              <EmptyState
                icon={HardDrive}
                message={
                  <>
                    <div className="font-medium">No models found yet</div>
                    <div className="text-xs text-text-dim">
                      Choose a file manually below, or download a model from
                      the catalog.
                    </div>
                  </>
                }
              />
            )}
          </div>

          <details className="border-t border-border pt-3">
            <summary className="cursor-pointer text-xs font-medium text-text-dim">
              Advanced: choose a model file manually
            </summary>
            <div className="mt-2 space-y-2">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <label className="block text-xs sm:col-span-2">
                  <span className="mb-1 block text-text-dim">
                    GGUF file path
                  </span>
                  <input
                    className="w-full rounded-md border border-border bg-bg px-2 py-1.5 font-mono text-xs"
                    placeholder={"C:\\models\\my-model.gguf"}
                    value={form.ggufPath}
                    onChange={(e) => setField("ggufPath", e.target.value)}
                  />
                </label>
                <label className="block text-xs sm:col-span-2">
                  <span className="mb-1 block text-text-dim">
                    mmproj path (vision, optional)
                  </span>
                  <input
                    className="w-full rounded-md border border-border bg-bg px-2 py-1.5 font-mono text-xs"
                    placeholder={"C:\\models\\mmproj.gguf"}
                    value={form.mmprojPath}
                    onChange={(e) => setField("mmprojPath", e.target.value)}
                  />
                </label>
                <label className="block text-xs">
                  <span className="mb-1 block text-text-dim">
                    Alias (optional)
                  </span>
                  <input
                    className="w-full rounded-md border border-border bg-bg px-2 py-1.5 text-xs"
                    placeholder="my-model"
                    value={form.alias}
                    onChange={(e) => setField("alias", e.target.value)}
                  />
                </label>
                <label className="block text-xs">
                  <span className="mb-1 block text-text-dim">
                    Context size (optional)
                  </span>
                  <input
                    type="number"
                    min={512}
                    step={512}
                    className="w-full rounded-md border border-border bg-bg px-2 py-1.5 text-xs"
                    placeholder="8192"
                    value={form.ctx}
                    onChange={(e) => setField("ctx", e.target.value)}
                  />
                </label>
                <label className="block text-xs sm:col-span-2">
                  <span className="mb-1 block text-text-dim">
                    Extra llama-server args (optional)
                  </span>
                  <input
                    className="w-full rounded-md border border-border bg-bg px-2 py-1.5 font-mono text-xs"
                    placeholder="--threads 8 --flash-attn"
                    value={form.extraArgs}
                    onChange={(e) => setField("extraArgs", e.target.value)}
                  />
                </label>
                <label className="block text-xs sm:col-span-2">
                  <span className="mb-1 block text-text-dim">
                    llama-server.exe path (optional)
                  </span>
                  <input
                    className="w-full rounded-md border border-border bg-bg px-2 py-1.5 font-mono text-xs"
                    placeholder={"C:\\path\\to\\llama-server.exe"}
                    value={form.serverExe}
                    onChange={(e) => setField("serverExe", e.target.value)}
                  />
                </label>
                <label className="flex items-center gap-2 text-xs sm:col-span-2">
                  <input
                    type="checkbox"
                    checked={formVision}
                    onChange={(e) => setFormVision(e.target.checked)}
                  />
                  <span className="text-text-dim">Vision model</span>
                </label>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className="ui-btn ui-btn-primary"
                  onClick={() => {
                    void onActivateFile();
                  }}
                  disabled={busy}
                >
                  {activate.isPending ? (
                    <Spinner size={14} />
                  ) : (
                    <Play size={14} />
                  )}
                  {activate.isPending ? "Activating…" : "Use this file"}
                </button>
              </div>

              {formError && <InlineError message={formError} />}
            </div>
          </details>

        </>
      )}
    </section>
  );
}

export default function Models() {
  const navigate = useNavigate();
  const toast = useToast();
  const query = useModels();
  const download = useDownloadModel();
  const environment = useEnvironment();

  const data = query.data;
  const serverModels = [
    ...(environment.data?.vision_models ?? []),
    ...(environment.data?.text_models ?? []),
  ];
  const normalise = (value: string) => value.toLowerCase().replace(/[^a-z0-9]/g, "");
  const isOnServer = (name: string) => {
    const wanted = normalise(name);
    // Exact match only. A partial match would claim "On server" for a similar
    // but different model (for example 7b-chat when the catalog lists 7b).
    return serverModels.some((model) => normalise(model) === wanted);
  };

  const [downloads, setDownloads] = useState<Record<string, ModelDownloadStatus>>({});
  const pollingRef = useRef(false);

  // Poll in-flight downloads (the status endpoint has existed unused; a
  // single-model download is not a first-run setup, so stay on this page).
  useEffect(() => {
    const active = Object.entries(downloads)
      .filter(([, s]) => s.state === "downloading")
      .map(([name]) => name);
    if (!active.length) return;
    const timer = window.setInterval(async () => {
      if (pollingRef.current) return;
      pollingRef.current = true;
      try {
      for (const name of active) {
        try {
          const st = await getModelDownloadStatus(name);
          if (st.state === "done") {
            setDownloads((prev) => {
              const next = { ...prev };
              delete next[name];
              return next;
            });
            toast.success(`${name} downloaded.`);
            void environment.refetch();
            void query.refetch();
          } else if (st.state === "error") {
            setDownloads((prev) => {
              const next = { ...prev };
              delete next[name];
              return next;
            });
            toast.error(`Download failed: ${st.error ?? "unknown error"}`);
          } else {
            setDownloads((prev) => ({ ...prev, [name]: st }));
          }
        } catch {
          /* transient poll failure: keep polling */
        }
      }
      } finally {
        pollingRef.current = false;
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [downloads, environment, query, toast]);

  const onDownload = async (name: string) => {
    try {
      await download.mutateAsync(name);
      setDownloads((prev) => ({
        ...prev,
        [name]: { state: "downloading", downloaded: 0, total: null, error: null },
      }));
      toast.info(`Downloading ${name}…`);
    } catch (err) {
      toast.error(String(err));
    }
  };

  if (query.isLoading) {
    return (
      <div className="space-y-4">
        <PageHeader
          icon={Boxes}
          title="Models"
          description="Available providers and models. Downloads are handled by the backend setup tooling."
        />
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Skeleton className="h-16" />
          <Skeleton className="h-16" />
        </div>
        <div className="ui-scroll overflow-x-auto ui-surface">
          <SkeletonRows rows={4} />
        </div>
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="space-y-4">
        <PageHeader
          icon={Boxes}
          title="Models"
          description="Available providers and models. Downloads are handled by the backend setup tooling."
        />
        <InlineError
          message={<>Failed to load models: {String(query.error)}</>}
          onRetry={() => {
            void query.refetch();
          }}
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold" tabIndex={-1}>
          Models
        </h2>
        <p className="text-sm text-text-dim">
          Available providers and models. Downloads are handled by the backend
          setup tooling.
        </p>
      </div>

      <div className="ui-surface">
        <div className="mb-1 flex items-center gap-2 text-xs font-medium text-text-dim">
          <Cpu size={14} /> Provider
        </div>
        <div className="text-sm">{data?.current_provider || "—"}</div>
        {(data?.providers.length ?? 0) > 1 && (
          <div className="mt-0.5 text-[11px] text-text-dim">
            Available: {(data?.providers ?? []).join(", ")}
          </div>
        )}
      </div>

      <LocalAISection />

      <div className={TABLE_SHELL_CLASS}>
        <table className={TABLE_CLASS}>
          <thead>
            <tr className={TABLE_HEAD_ROW_CLASS}>
              <th className={TABLE_HEAD_CLASS}>Provider</th>
              <th className={TABLE_HEAD_CLASS}>Model</th>
              <th className={TABLE_HEAD_RIGHT_CLASS}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {(data?.catalog ?? []).map((m, i) => (
              <tr
                key={`${m.provider}-${m.name}-${i}`}
                className="border-b border-border/60"
              >
                <td className="px-3 py-1.5">{m.provider}</td>
                <td className="px-3 py-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span>{m.name}</span>
                    {/vl|vision/i.test(m.name) && (
                      <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-semibold text-accent">
                        Vision
                      </span>
                    )}
                    {isOnServer(m.name) ? (
                      <span className="rounded-full border border-ok/30 bg-ok/10 px-2 py-0.5 text-[10px] font-semibold text-ok">
                        On server
                      </span>
                    ) : (
                      <span className="rounded-full border border-border bg-bg px-2 py-0.5 text-[10px] text-text-dim">
                        Catalog
                      </span>
                    )}
                  </div>
                </td>
                <td className="px-3 py-1.5">
                  <div className="flex flex-col items-end gap-1.5">
                    {downloads[m.name] && (
                      <div className="w-44">
                        <ProgressBar
                          value={
                            downloads[m.name].total
                              ? (downloads[m.name].downloaded / downloads[m.name].total!) * 100
                              : 33
                          }
                          ariaLabel={`Downloading ${m.name}`}
                        />
                        <div className="mt-0.5 text-right text-[10px] text-text-dim">
                          {downloads[m.name].total
                            ? `${fmtMB(downloads[m.name].downloaded)} / ${fmtMB(downloads[m.name].total!)}`
                            : "Downloading…"}
                        </div>
                      </div>
                    )}
                    {!isOnServer(m.name) && (
                      <Tooltip side="left" label={`Download ${m.name}`}>
                        <button
                          className="ui-btn ui-btn-secondary"
                          onClick={() => onDownload(m.name)}
                          disabled={download.isPending || !!downloads[m.name]}
                        >
                          {downloads[m.name] ? <Spinner size={13} /> : <Download size={13} />}
                          {downloads[m.name] ? "Downloading…" : "Download"}
                        </button>
                      </Tooltip>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {(data?.catalog ?? []).length === 0 && (
              <tr>
                <td
                  colSpan={3}
                >
                  <EmptyState
                    icon={Boxes}
                    message="No models in catalog. Run setup to install a local model."
                    actionLabel="Open AI setup"
                    onAction={() => navigate("/setup")}
                  />
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
