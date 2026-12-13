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
  useTestModel,
} from "../hooks/api";
import { useToast } from "../store";
import { Skeleton, SkeletonRows, Spinner } from "../components/Skeleton";
import { Tooltip } from "../components/Tooltip";
import {
  ApiError,
  getModelDownloadStatus,
  type ActivateModelPayload,
  type InstalledModel,
  type LocalModelServer,
  type ModelDownloadStatus,
  type TestModelResponse,
} from "../api/client";
import { InlineError } from "../ui/InlineError";
import { ProgressBar } from "../ui/ProgressBar";
import { EmptyState } from "../ui/EmptyState";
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

function ServerStatus({ server }: { server: LocalModelServer }) {
  const label = server.running
    ? server.owned
      ? "Running (started by this app)"
      : "Running (external)"
    : "Not running";
  const tone = server.running
    ? server.owned
      ? "border-ok/30 bg-ok/10 text-ok"
      : "border-warn/30 bg-warn/10 text-warn"
    : "border-border bg-bg text-text-dim";
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span className={`${BADGE_CLASS} ${tone}`}>{label}</span>
      {server.running && server.base_url && (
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

function LocalAISection() {
  const toast = useToast();
  const installed = useInstalledModels();
  const environment = useEnvironment();
  const activate = useActivateModel();
  const testModel = useTestModel();

  const [form, setForm] = useState<LocalModelForm>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [activateError, setActivateError] = useState<{
    message: string;
    logTail: string;
  } | null>(null);
  const [testResult, setTestResult] = useState<TestModelResponse | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const setField = (key: keyof LocalModelForm, value: string) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const prefill = (model: InstalledModel) => {
    setForm((prev) => ({
      ...prev,
      ggufPath: model.path,
      mmprojPath: model.mmproj ?? "",
    }));
    setFormError(null);
    setActivateError(null);
  };

  const onActivate = async () => {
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

    setFormError(null);
    setActivateError(null);
    try {
      const res = await activate.mutateAsync(payload);
      if (!res.ok) {
        setActivateError({
          message: res.message || `Could not activate ${res.model}.`,
          logTail: res.log_tail,
        });
        return;
      }
      toast.success(res.message || `Activated ${res.model}.`);
      await Promise.all([installed.refetch(), environment.refetch()]);
    } catch (err) {
      setActivateError(activationFailure(err));
    }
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

      {installed.data && (
        <>
          {installed.data.active ? (
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium">
                  {installed.data.active.alias || installed.data.active.name}
                </span>
                {installed.data.active.vision && <VisionBadge />}
              </div>
              <div
                className="text-xs text-text-dim"
                title={installed.data.active.path}
              >
                {middleTruncate(installed.data.active.path, 90)}
              </div>
              {installed.data.active.mmproj && (
                <div
                  className="text-[11px] text-text-dim"
                  title={installed.data.active.mmproj}
                >
                  mmproj: {middleTruncate(installed.data.active.mmproj, 80)}
                </div>
              )}
            </div>
          ) : (
            <div className="text-xs text-text-dim">
              No local model active. Pick one below or point at a GGUF file.
            </div>
          )}

          <div className="space-y-2 border-t border-border pt-3">
            <div className="text-xs font-medium text-text-dim">
              Use a model from disk
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <label className="block text-xs sm:col-span-2">
                <span className="mb-1 block text-text-dim">GGUF file path</span>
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
                <span className="mb-1 block text-text-dim">Alias (optional)</span>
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
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className="ui-btn ui-btn-primary"
                onClick={() => {
                  void onActivate();
                }}
                disabled={activate.isPending}
              >
                {activate.isPending ? <Spinner size={14} /> : <Play size={14} />}
                {activate.isPending ? "Activating…" : "Activate model"}
              </button>
              <button
                type="button"
                className="ui-btn ui-btn-secondary"
                onClick={() => {
                  void onTest();
                }}
                disabled={testModel.isPending}
              >
                {testModel.isPending ? (
                  <Spinner size={14} />
                ) : (
                  <FlaskConical size={14} />
                )}
                {testModel.isPending ? "Testing…" : "Test model"}
              </button>
            </div>

            {formError && <InlineError message={formError} />}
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
          </div>

          <div>
            <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-xs font-medium text-text-dim">
                Discovered models
              </span>
              <span
                className="text-[10px] text-text-dim"
                title={installed.data.model_dir}
              >
                {middleTruncate(installed.data.model_dir, 70)}
              </span>
            </div>
            <div className={TABLE_SHELL_CLASS}>
              <table className={TABLE_CLASS}>
                <thead>
                  <tr className={TABLE_HEAD_ROW_CLASS}>
                    <th className={TABLE_HEAD_CLASS}>Model</th>
                    <th className={TABLE_HEAD_CLASS}>Size</th>
                    <th className={TABLE_HEAD_CLASS}>Flags</th>
                    <th className={TABLE_HEAD_RIGHT_CLASS}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {installed.data.models.map((m) => (
                    <tr key={m.path} className="border-b border-border/60">
                      <td className="px-3 py-1.5">
                        <div className="font-medium" title={m.path}>
                          {middleTruncate(m.name, 60)}
                        </div>
                        <div
                          className="text-[10px] text-text-dim"
                          title={m.path}
                        >
                          {middleTruncate(m.path, 80)}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-3 py-1.5 text-xs">
                        {fmtSize(m.size_bytes)}
                      </td>
                      <td className="px-3 py-1.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {m.vision && <VisionBadge />}
                          {m.active && <ActiveBadge />}
                        </div>
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        <button
                          type="button"
                          className="ui-btn ui-btn-secondary"
                          onClick={() => prefill(m)}
                          disabled={activate.isPending}
                        >
                          Use
                        </button>
                      </td>
                    </tr>
                  ))}
                  {installed.data.models.length === 0 && (
                    <tr>
                      <td colSpan={4}>
                        <EmptyState
                          icon={HardDrive}
                          message={`No GGUF models found in ${middleTruncate(
                            installed.data.model_dir,
                            60
                          )}.`}
                        />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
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

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="ui-surface">
          <div className="mb-1 flex items-center gap-2 text-xs font-medium text-text-dim">
            <Cpu size={14} /> Current provider
          </div>
          <div className="text-sm">{data?.current_provider || "—"}</div>
        </div>
        <div className="ui-surface">
          <div className="mb-1 flex items-center gap-2 text-xs font-medium text-text-dim">
            <Boxes size={14} /> Providers
          </div>
          <div className="text-sm">
            {(data?.providers ?? []).join(", ") || "—"}
          </div>
        </div>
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
                    <Tooltip
                      side="left"
                      label={
                        isOnServer(m.name)
                          ? "Already available on the running server"
                          : `Download ${m.name}`
                      }
                    >
                      <button
                        className="ui-btn ui-btn-secondary"
                        onClick={() => onDownload(m.name)}
                        disabled={
                          download.isPending || isOnServer(m.name) || !!downloads[m.name]
                        }
                      >
                        {downloads[m.name] ? <Spinner size={13} /> : <Download size={13} />}
                        {downloads[m.name] ? "Downloading…" : "Download"}
                      </button>
                    </Tooltip>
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

      {data && (data.models ?? []).length > 0 && (
        <div className="ui-surface">
          <label className="mb-1 block text-xs font-medium text-text-dim">
            Available models (current provider)
          </label>
          <div className="text-sm text-text-dim">
            {(data.models ?? []).join(", ")}
          </div>
        </div>
      )}
    </div>
  );
}
