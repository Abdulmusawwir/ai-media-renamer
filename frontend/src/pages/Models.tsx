import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { Download, Cpu, Boxes } from "lucide-react";
import { useEnvironment, useModels, useDownloadModel } from "../hooks/api";
import { useToast } from "../store";
import { Skeleton, SkeletonRows, Spinner } from "../components/Skeleton";
import { Tooltip } from "../components/Tooltip";
import { getModelDownloadStatus, type ModelDownloadStatus } from "../api/client";

const fmtMB = (n: number) => `${(n / 1048576).toFixed(1)} MB`;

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
        <div className="ui-inline-error flex flex-wrap items-center justify-between gap-2" role="alert">
          <span>Failed to load models: {String(query.error)}</span>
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

      <div className="ui-scroll overflow-x-auto rounded-lg border border-border bg-bg-elev">
        <table className="ui-table w-full border-collapse text-sm">
          <thead>
            <tr className="border-b border-border">
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Provider
              </th>
              <th className="px-3 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Model
              </th>
              <th className="px-3 py-2 text-right text-[11px] font-semibold uppercase tracking-wide text-text-dim">
                Actions
              </th>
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
                        <div
                          className="h-2 w-full overflow-hidden rounded-full bg-bg-elev-2"
                          role="progressbar"
                          aria-label={`Downloading ${m.name}`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={
                            downloads[m.name].total
                              ? Math.round(
                                  (downloads[m.name].downloaded / downloads[m.name].total!) * 100,
                                )
                              : undefined
                          }
                        >
                          <div
                            className="h-full bg-accent transition-[width] duration-200"
                            style={{
                              width: downloads[m.name].total
                                ? `${Math.min(100, (downloads[m.name].downloaded / downloads[m.name].total!) * 100)}%`
                                : "33%",
                            }}
                          />
                        </div>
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
                  <div className="ui-empty">
                    <span className="ui-empty-icon"><Boxes size={18} /></span>
                    <span>No models in catalog. Run setup to install a local model.</span>
                    <button
                      type="button"
                      className="ui-btn ui-btn-primary ui-empty-action"
                      onClick={() => navigate("/setup")}
                    >
                      Open AI setup
                    </button>
                  </div>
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
