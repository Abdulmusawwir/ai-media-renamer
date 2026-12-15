import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Check, Download, FolderOpen, Minus, RefreshCw, Sparkles, Square, X } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { Tooltip } from "../components/Tooltip";
import { Spinner } from "../components/Skeleton";
import { useToast } from "../store";
import { desktop, isDesktop } from "../desktop";
import {
  cancelSetup,
  getSetupPlan,
  getSetupStatus,
  startSetup,
  type SetupStatus,
} from "../api/client";
import { InlineError } from "../ui/InlineError";
import { ProgressBar } from "../ui/ProgressBar";

const INITIAL_STATUS: SetupStatus = {
  running: false,
  success: null,
  error: null,
  profile: [],
  label: "",
  info: "",
  progress: 0,
  events: [],
};

// Frameless setup window chrome (decorations are off for this window), so
// the title bar matches the app instead of using the native Windows bar.
function SetupTitleBar() {
  if (!isDesktop) return null;
  const act = async (kind: "minimize" | "toggleMaximize" | "close") => {
    try {
      const { getCurrentWindow } = await import("@tauri-apps/api/window");
      const win = getCurrentWindow();
      if (kind === "minimize") await win.minimize();
      else if (kind === "toggleMaximize") await win.toggleMaximize();
      else await win.close();
    } catch {
      /* window controls are best-effort */
    }
  };
  return (
    <div
      data-tauri-drag-region
      className="flex h-10 items-center justify-between border-b border-border bg-bg-elev px-3"
    >
      <span data-tauri-drag-region className="text-xs font-medium text-text-dim">
        AI setup
      </span>
      <div className="flex items-center gap-1">
        <button
          type="button"
          aria-label="Minimize"
          className="ui-btn-icon"
          onClick={() => void act("minimize")}
        >
          <Minus size={14} />
        </button>
        <button
          type="button"
          aria-label="Maximize or restore"
          className="ui-btn-icon"
          onClick={() => void act("toggleMaximize")}
        >
          <Square size={13} />
        </button>
        <button
          type="button"
          aria-label="Close"
          className="ui-btn-icon hover:text-danger"
          onClick={() => void act("close")}
        >
          <X size={14} />
        </button>
      </div>
    </div>
  );
}

export default function Setup() {
  const navigate = useNavigate();
  const toast = useToast();
  const [plan, setPlan] = useState<Awaited<ReturnType<typeof getSetupPlan>> | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [phase, setPhase] = useState<"select" | "confirm" | "running" | "done" | "failed">("select");
  const [status, setStatus] = useState<SetupStatus>(INITIAL_STATUS);
  const [busy, setBusy] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);
  const [useOwnModels, setUseOwnModels] = useState(false);

  const loadPlan = async () => {
    setPlanError(null);
    try {
      const data = await getSetupPlan();
      setPlan(data);
      // Someone who already runs llama.cpp should not be nudged into a
      // multi-GB download, so the option starts on when models are found.
      setUseOwnModels((data.local_models ?? []).length > 0);
    } catch (err) {
      setPlanError(String(err));
    }
  };

  // Load once. useToast() returns a fresh object on every render, so depending
  // on a callback built from it would refetch in a loop.
  useEffect(() => {
    let cancelled = false;
    loadPlan().catch(() => undefined); // errors surface in the inline panel
    void getSetupStatus()
      .then((next) => {
        if (!cancelled) setStatus(next);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (phase !== "running") return;
    const timer = window.setInterval(() => {
      void getSetupStatus()
        .then((next) => {
          setStatus(next);
          if (!next.running) setPhase(next.success ? "done" : "failed");
        })
        .catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [phase]);

  const toggle = (key: string) =>
    setSelected((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    );

  const onStart = async () => {
    if (!selected.length) {
      toast.error("Select at least one thing you plan to rename.");
      return;
    }
    setBusy(true);
    try {
      await startSetup(selected, useOwnModels);
      setStatus(INITIAL_STATUS);
      setPhase("running");
      toast.info("Setup started.");
    } catch (err) {
      toast.error(`Could not start setup: ${String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const onCancel = async () => {
    setBusy(true);
    try {
      await cancelSetup();
      toast.info("Setup cancelled.");
    } catch (err) {
      toast.error(`Could not cancel setup: ${String(err)}`);
    } finally {
      setBusy(false);
      // Phase transition happens via status polling (done/failed), so a
      // cancelled run lands on the failure screen with Try again.
    }
  };

  const onClose = async () => {
    if (isDesktop) {
      try {
        await desktop.closeSetup();
        return;
      } catch (err) {
        toast.error(`Could not close the setup window: ${String(err)}`);
      }
    }
    navigate("/analysis");
  };

  const finished = status.success !== null && !status.running;
  const localModels = plan?.local_models ?? [];
  const localNames = localModels.slice(0, 3).map((model) => model.name);
  const moreNames = localModels.length - localNames.length;
  const localSummary = localNames.length
    ? `${localNames.join(", ")}${moreNames > 0 ? ` and ${moreNames} more` : ""}`
    : "";
  const localFolders = Array.from(
    new Set(localModels.map((model) => model.folder).filter(Boolean))
  );
  const folderSummary = localFolders.slice(0, 2).join(", ") +
    (localFolders.length > 2 ? ` and ${localFolders.length - 2} more` : "");
  const selectedNeeds = Array.from(
    new Set(
      selected.flatMap(
        (key) => plan?.use_cases.find((item) => item.key === key)?.needs ?? []
      )
    )
  ).sort();

  return (
    <div className="min-h-screen bg-bg text-text">
      <SetupTitleBar />
      <main className="mx-auto w-full max-w-3xl space-y-4 p-6">
      <PageHeader
        icon={Sparkles}
        title="AI setup"
        description="Install everything the app needs, once. You can always change this later."
      />

      {phase === "select" && (
        <>
          {planError && (
            <InlineError
              message={<>Could not load the setup plan: {planError}</>}
              onRetry={() => {
                void loadPlan();
              }}
            />
          )}
          <div className="ui-surface">
            <div className="mb-3 text-sm font-medium">What do you plan to rename?</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {(plan?.use_cases ?? []).map((item) => {
                const active = selected.includes(item.key);
                return (
                  <button
                    key={item.key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => toggle(item.key)}
                    className={`flex items-start gap-3 rounded-lg border px-3 py-3 text-left transition-colors ${
                      active
                        ? "border-accent bg-accent/10"
                        : "border-border bg-bg hover:border-accent/60"
                    }`}
                  >
                    <span
                      className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded border ${
                        active ? "border-accent bg-accent text-white" : "border-border"
                      }`}
                    >
                      {active && <Check size={13} />}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-sm font-medium text-text">{item.label}</span>
                      <span className="block text-xs text-text-dim">{item.desc}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="ui-surface">
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={useOwnModels}
                onChange={(e) => setUseOwnModels(e.target.checked)}
              />
              <span className="min-w-0">
                <span className="block text-sm font-medium">
                  I already have llama.cpp and my own models
                </span>
                <span className="block text-xs text-text-dim">
                  {localModels.length > 0
                    ? `Found ${localModels.length} on this machine: ${localSummary}. Nothing is downloaded — your launcher settings are reused.`
                    : "Nothing is downloaded. Setup finishes without a model, and you pick a GGUF file in Models."}
                </span>
                {localModels.length > 0 && folderSummary && (
                  <span className="mt-1 block text-xs text-text-dim">
                    Looking in {folderSummary}. A model kept elsewhere can still be picked
                    under Advanced on the Models page.
                  </span>
                )}
              </span>
            </label>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="text-xs text-text-dim">
              {selected.length === 0
                ? "Nothing selected yet."
                : `${selected.length} selected — we will show the download plan first.`}
            </div>
            <div className="flex gap-2">
              <button className="ui-btn ui-btn-secondary" onClick={onClose}>
                Not now
              </button>
              {finished && (
                <button className="ui-btn ui-btn-secondary" onClick={onClose}>
                  Back to app
                </button>
              )}
              <button
                className="ui-btn ui-btn-primary"
                disabled={!selected.length || !plan}
                onClick={() => setPhase("confirm")}
              >
                Review plan
              </button>
            </div>
          </div>

          {finished && (
            <div
              className={`rounded-lg border px-4 py-3 text-sm ${
                status.success
                  ? "border-ok/30 bg-ok/10 text-text"
                  : "border-danger/40 bg-danger/10 text-danger"
              }`}
            >
              {status.success
                ? "Setup completed. Your AI workspace is ready."
                : `Setup did not complete: ${status.error ?? "unknown error"}`}
            </div>
          )}
        </>
      )}

      {phase === "confirm" && (
        <div className="ui-surface space-y-3">
          <div className="flex items-center gap-2 text-sm font-medium">
            <Download size={16} className="text-accent" />
            {useOwnModels ? "What setup will do" : "Download plan"}
          </div>
          <div className="flex flex-wrap gap-2">
            {selectedNeeds.map((need) => (
              <span
                key={need}
                className="rounded-full border border-border bg-bg px-2.5 py-1 text-[11px] text-text-dim"
              >
                {need.replace(/_/g, " ")}
              </span>
            ))}
            {!useOwnModels &&
              selectedNeeds.includes("vision_model") &&
              plan?.recommendations.vision && (
                <span className="rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] font-semibold text-accent">
                  {plan.recommendations.vision}
                </span>
              )}
            {!useOwnModels &&
              selectedNeeds.includes("text_model") &&
              !selectedNeeds.includes("vision_model") &&
              plan?.recommendations.text && (
                <span className="rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] font-semibold text-accent">
                  {plan.recommendations.text}
                </span>
              )}
            {useOwnModels && (
              <span className="rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] font-semibold text-accent">
                no download
              </span>
            )}
          </div>
          <p className="text-xs text-text-dim">
            {useOwnModels ? (
              localModels.length > 0 ? (
                <>
                  Your existing llama.cpp stays untouched and the app is pointed at{" "}
                  <span className="text-text">{localModels[0].name}</span>
                  {localModels[0].vision ? " (reads images)" : " (text only)"}. You can switch
                  models any time in Models.
                </>
              ) : (
                <>
                  No model is downloaded. Setup finishes without one — open Models
                  afterwards and pick a GGUF file you already have.
                </>
              )
            ) : (
              <>
                {selectedNeeds.includes("vision_model") &&
                  "A vision model is about 4.7 GB with a 0.7 GB projector. "}
                {selectedNeeds.includes("text_model") &&
                  !selectedNeeds.includes("vision_model") &&
                  "A text model is about 2.1 GB. "}
                Downloads use the local AI server and stay on this machine.
              </>
            )}
          </p>
          {!useOwnModels &&
            plan?.disk_free_bytes != null &&
            plan.disk_free_bytes <
              selectedNeeds.reduce(
                (sum, need) =>
                  sum +
                  (need === "vision_model"
                    ? 5.4e9
                    : need === "text_model"
                      ? 2.1e9
                      : need === "llamacpp"
                        ? 0.3e9
                        : 0),
                0,
              ) && (
              <p className="text-sm text-warn" role="alert">
                Only {(plan.disk_free_bytes / 1e9).toFixed(1)} GB free on this drive - this
                download needs more than that. Free up space first, or downloads will fail
                part-way (they can resume).
              </p>
            )}
          <div className="flex flex-wrap justify-end gap-2">
            <button className="ui-btn ui-btn-secondary" onClick={() => setPhase("select")}>
              Change selection
            </button>
            <button className="ui-btn ui-btn-primary" onClick={onStart} disabled={busy}>
              {busy ? <Spinner size={14} /> : <Download size={14} />}
              Start setup
            </button>
          </div>
        </div>
      )}

      {phase === "running" && (
        <div className="ui-surface space-y-3">
          <div className="flex items-center gap-2 text-sm font-medium">
            {status.running ? <Spinner size={16} /> : <Check size={16} className="text-ok" />}
            {status.label || "Preparing setup…"}
          </div>
          <ProgressBar value={status.progress} ariaLabel="Setup progress" />
          {status.info && <p className="text-xs text-text-dim">{status.info}</p>}
          <div className="h-44 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-bg p-2 font-mono text-xs leading-relaxed text-text-dim">
            {status.events
              .map((event) =>
                [event.label, event.info].filter(Boolean).join(" — ")
              )
              .filter(Boolean)
              .join("\n")}
          </div>
          <div className="flex justify-end gap-2">
            <Tooltip label="Stop at the next setup step">
              <button className="ui-btn ui-btn-secondary" onClick={onCancel} disabled={busy || !status.running}>
                <X size={14} /> Cancel setup
              </button>
            </Tooltip>
            {!status.running && (
              <button className="ui-btn ui-btn-primary" onClick={onClose}>
                <FolderOpen size={14} /> Back to app
              </button>
            )}
          </div>
        </div>
      )}

      {phase === "done" && (
        <div className="ui-surface space-y-3" role="status">
          <div className="flex items-center gap-2 text-sm font-medium">
            <Check size={16} className="text-ok" /> AI is ready
          </div>
          <p className="text-sm text-text-dim">
            {status.info || status.label || "Setup completed. Your AI workspace is ready."}
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <button className="ui-btn ui-btn-secondary" onClick={() => setPhase("select")}>
              Run setup again
            </button>
            <button className="ui-btn ui-btn-primary" onClick={onClose}>
              <FolderOpen size={16} /> Back to Analysis
            </button>
          </div>
        </div>
      )}

      {phase === "failed" && (
        <div className="ui-surface space-y-3" role="alert">
          <div className="flex items-center gap-2 text-sm font-medium">
            <X size={16} className="text-danger" /> Setup didn’t finish
          </div>
          <p className="text-sm text-danger">
            {status.error || "Setup stopped before finishing. Check cache/debug.log for details."}
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <button className="ui-btn ui-btn-secondary" onClick={() => navigate("/models")}>
              Open Models
            </button>
            <button className="ui-btn ui-btn-primary" onClick={() => setPhase("select")}>
              Try again
            </button>
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 text-xs text-text-dim">
        <RefreshCw size={13} />
        Setup details are logged in <code>cache/debug.log</code> if something fails.
      </div>
      </main>
    </div>
  );
}
