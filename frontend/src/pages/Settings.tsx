import { PageHeader } from "../components/PageHeader";
import { useEffect, useRef, useState } from "react";
import { useInRouterContext, useNavigate } from "react-router-dom";
import { Save, RefreshCw, Cpu, Sparkles, FolderOpen, FileText, Download, ExternalLink, Film, Mic } from "lucide-react";
import { useConfig, useInstalledModels, usePutConfig } from "../hooks/api";
import { useStore, useToast } from "../store";
import { Skeleton } from "../components/Skeleton";
import { getDiagnostics, type Json } from "../api/client";
import { desktop, isDesktop } from "../desktop";
import { formatUpdateError } from "../desktop/updateErrors";
import { Tooltip } from "../components/Tooltip";
import ConfirmDialog from "../components/ConfirmDialog";
import { InlineError } from "../ui/InlineError";
import { SmallButton } from "../ui/SmallButton";

/**
 * Whisper sizes the speech-to-text step may use. Mirrors the engine
 * allow-list (``engine.WHISPER_MODEL_SIZES``): the server rejects anything
 * else, so these labels are the whole story the UI can offer.
 */
export const WHISPER_OPTIONS = [
  { value: "tiny", label: "Tiny - fastest, least accurate (~40 MB)" },
  { value: "base", label: "Base - default, good for English (~75 MB)" },
  { value: "small", label: "Small - better for other languages (~250 MB)" },
  { value: "medium", label: "Medium - strongest for other languages, slower (~800 MB)" },
  { value: "large-v3", label: "Large v3 - most accurate, largest (~1.5 GB)" },
];

/** A model-folder setting may be a list or a ;-separated string. */
function folderList(value: unknown): string[] {
  const parts = Array.isArray(value)
    ? value
    : typeof value === "string"
      ? value.split(";")
      : [];
  return parts.map((part) => String(part).trim()).filter(Boolean);
}

/** Hardware shape the frame suggestion needs (a subset of HardwareInfo). */
interface HardwareHint {
  vram_total_mb: number;
  ram_mb: number;
  gpus?: unknown[];
}

/**
 * Advisory frame count for this machine, mirroring
 * engine.suggested_video_frames(): more frames cost more time, so a small GPU
 * gets fewer. Auto follows this; an explicit choice in Settings overrides it.
 */
export function suggestedFrameCount(hardware?: HardwareHint | null): number | null {
  if (!hardware) return null;
  const mb = hardware.vram_total_mb > 0 ? hardware.vram_total_mb : hardware.ram_mb;
  const gb = mb / 1024;
  if (gb < 8) return 1;
  if (gb < 16) return 2;
  if (gb < 32) return 3;
  return 4;
}

/**
 * Settings is rendered without a router in unit tests, where useNavigate
 * throws. Split the hook into an inner component so the link only mounts when
 * a router is actually present.
 */
function ManageModelsLink() {
  const inRouter = useInRouterContext();
  if (!inRouter) return null;
  return <ManageModelsLinkButton />;
}

function ManageModelsLinkButton() {
  const navigate = useNavigate();
  return (
    <button
      type="button"
      className="mt-1 text-xs text-accent underline"
      onClick={() => navigate("/models")}
    >
      Manage models
    </button>
  );
}

export default function Settings() {
  const toast = useToast();
  const query = useConfig();
  const config = useStore((s) => s.config);
  const setConfig = useStore((s) => s.setConfig);
  const put = usePutConfig();

  const [text, setText] = useState<string>("");
  const [dirty, setDirty] = useState(false);
  const [closeToTray, setCloseToTray] = useState<boolean>(true);
  const [scanDirs, setScanDirs] = useState<string[]>([]);
  const [newFolder, setNewFolder] = useState("");
  const [foldersDirty, setFoldersDirty] = useState(false);
  const [foldersError, setFoldersError] = useState("");
  const [seededDirsKey, setSeededDirsKey] = useState("");
  const [framesError, setFramesError] = useState("");
  const [whisperError, setWhisperError] = useState("");
  const installedModels = useInstalledModels();
  const pendingUpdateCheck = useStore((s) => s.pendingUpdateCheck);
  const setPendingUpdateCheck = useStore((s) => s.setPendingUpdateCheck);

  const [updateState, setUpdateState] = useState<
    "idle" | "checking" | "up-to-date" | "available" | "downloading" | "installing" | "error"
  >("idle");
  const [updateInfo, setUpdateInfo] = useState<{ version: string; notes?: string; date?: string } | null>(null);
  const [updateProgress, setUpdateProgress] = useState<number>(0);
  const [updateError, setUpdateError] = useState<string>("");
  const [showInstallConfirm, setShowInstallConfirm] = useState(false);
  // Guards against a tray event and the Settings button finishing out of order.
  const checkSeq = useRef(0);

  useEffect(() => {
    if (!isDesktop) return;
    desktop
      .invoke<{ close_to_tray: boolean }>("get_shell_settings")
      .then((s) => setCloseToTray(Boolean(s?.close_to_tray)))
      .catch(() => undefined);
  }, []);

  const runUpdateCheck = async () => {
    if (!isDesktop) return;
    const seq = ++checkSeq.current;
    setUpdateState("checking");
    setUpdateError("");
    try {
      const u = await desktop.checkForUpdate();
      if (seq !== checkSeq.current) return;
      if (!u) {
        setUpdateInfo(null);
        setUpdateState("up-to-date");
      } else {
        setUpdateInfo(u);
        setUpdateState("available");
      }
    } catch (err) {
      if (seq !== checkSeq.current) return;
      setUpdateError(formatUpdateError(err));
      setUpdateState("error");
    }
  };

  useEffect(() => {
    if (!isDesktop) return;
    if (!pendingUpdateCheck) return;
    setPendingUpdateCheck(false);
    runUpdateCheck();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingUpdateCheck]);

  // Tray "Check for Updates" triggers the same flow.
  useEffect(() => {
    if (!isDesktop) return;
    let unlisten: (() => void) | undefined;
    desktop
      .listen("desktop://check-updates", () => {
        runUpdateCheck();
      })
      .then((u) => {
        unlisten = u;
      })
      .catch(() => undefined);
    return () => {
      unlisten?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isDesktop]);

  const proceedInstall = async () => {
    if (!updateInfo) return;
    setUpdateState("downloading");
    setUpdateProgress(0);
    try {
      await desktop.downloadAndInstall(updateInfo, (e: unknown) => {
        const ev = e as { event?: string; data?: { contentLength?: number; chunkLength?: number } };
        if (ev?.event === "Started") {
          setUpdateProgress(0);
        } else if (ev?.event === "Progress") {
          setUpdateProgress((p) => p + (ev.data?.chunkLength ?? 0));
        }
      });
      setUpdateState("installing");
      await desktop.relaunch();
    } catch (err) {
      setUpdateError(formatUpdateError(err));
      setUpdateState("error");
    }
  };

  const installUpdate = async () => {
    if (!updateInfo) return;
    if (updateState === "downloading" || updateState === "installing") return;
    // Guard: check backend busy state first; confirm in-app when busy
    // (replaces the old window.confirm).
    try {
      const status = await desktop.invoke<{
        analysis_running: boolean;
        commit_running: boolean;
        model_downloads_running: boolean;
        model_migration_running: boolean;
        setup_running: boolean;
      }>("get_backend_status");
      const busy =
        status.analysis_running ||
        status.commit_running ||
        status.model_downloads_running ||
        status.model_migration_running ||
        status.setup_running;
      if (busy) {
        setShowInstallConfirm(true);
        return;
      }
    } catch {
      /* backend unreachable — treat as not busy */
    }
    await proceedInstall();
  };

  // Seed the editor when the query resolves with fresh config.
  const [seededKey, setSeededKey] = useState<string>("");
  const key = String(query.dataUpdatedAt);
  if (key !== seededKey && query.data) {
    setText(JSON.stringify(query.data, null, 2));
    setSeededKey(key);
    setDirty(false);
  }

  const save = async () => {
    try {
      const parsed = JSON.parse(text) as Json;
      const res = await put.mutateAsync(parsed);
      setConfig(res);
      setText(JSON.stringify(res, null, 2));
      setDirty(false);
      toast.success("Config saved.");
    } catch (err) {
      toast.error(`Invalid JSON or save failed: ${String(err)}`);
    }
  };

  const reload = () => {
    query.refetch();
    toast.info("Reloading config…");
  };

  if (query.isLoading) {
    return (
      <div className="space-y-4">
        <PageHeader
          icon={Cpu}
          title="Settings"
          description="View and edit the engine configuration (saved to config.json on the backend)."
        />
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Skeleton className="h-20" />
          <Skeleton className="h-20" />
        </div>
        <Skeleton className="h-96" />
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="space-y-4">
        <PageHeader
          icon={Cpu}
          title="Settings"
          description="View and edit the engine configuration (saved to config.json on the backend)."
        />
        <InlineError
          message={<>Failed to load settings: {String(query.error)}</>}
          onRetry={() => {
            void query.refetch();
          }}
        />
      </div>
    );
  }

  const provider =
    (config?.model as Json | undefined)?.current_provider ??
    (config?.model as Json | undefined)?.last_provider ??
    "—";
  const profileKeys = config?.prompt_profiles
    ? Object.keys(
        ((config.prompt_profiles as Json).profiles as Json) ?? {}
      )
    : [];

  const hardware = installedModels.data?.hardware;
  const hardwareGb = hardware
    ? Math.round(
        ((hardware.vram_total_mb > 0 ? hardware.vram_total_mb : hardware.ram_mb) / 1024) * 10
      ) / 10
    : null;
  const suggestedFrames = suggestedFrameCount(hardware);
  // Auto is the absence of a choice - or the 0 sentinel Settings saves when
  // the user picks Auto again. An explicit 1-5 is the user's own choice,
  // clamped like the engine so a hand-edited config never empties the select.
  const rawFrames = (config?.preview as Json | undefined)?.video_frames;
  const parsedFrames = rawFrames === undefined || rawFrames === null ? NaN : Number(rawFrames);
  const explicitFrames =
    Number.isFinite(parsedFrames) && parsedFrames > 0
      ? Math.max(1, Math.min(5, Math.round(parsedFrames)))
      : null;
  const effectiveFrames = explicitFrames ?? suggestedFrames ?? 2;
  const selectFrames = explicitFrames === null ? "auto" : String(explicitFrames);

  const llamacpp = ((config?.model as Json | undefined)?.llamacpp as Json | undefined) ?? {};
  const modelDir = String(llamacpp.model_dir ?? "").trim();
  const configuredDirs = folderList(llamacpp.scan_dirs);
  const dirsKey = configuredDirs.join("\n");
  if (!foldersDirty && dirsKey !== seededDirsKey) {
    setScanDirs(configuredDirs);
    setSeededDirsKey(dirsKey);
  }

  const addFolder = (folder?: string) => {
    const value = (folder ?? newFolder).trim();
    if (!value) return;
    setScanDirs((prev) =>
      prev.some((dir) => dir.toLowerCase() === value.toLowerCase()) ? prev : [...prev, value]
    );
    setNewFolder("");
    setFoldersDirty(true);
    setFoldersError("");
  };

  const removeFolder = (folder: string) => {
    setScanDirs((prev) => prev.filter((dir) => dir !== folder));
    setFoldersDirty(true);
    setFoldersError("");
  };

  const pickModelFolder = async () => {
    try {
      const picked = await desktop.pickFolder();
      if (picked) addFolder(picked);
    } catch (err) {
      toast.error(`Could not open the folder picker: ${String(err)}`);
    }
  };

  const saveFolders = async () => {
    setFoldersError("");
    try {
      const res = await put.mutateAsync({ model: { llamacpp: { scan_dirs: scanDirs } } });
      setConfig(res);
      setFoldersDirty(false);
      toast.success("Model folders saved.");
    } catch (err) {
      setFoldersError(err instanceof Error ? err.message : String(err));
      toast.error("Could not save model folders.");
    }
  };

  // Unknown/missing resolves to base, exactly like the engine fallback, so
  // the select never shows a value the backend would not honour.
  const rawWhisper = String(
    ((config?.model as Json | undefined)?.whisper_model ?? "")
  ).trim().toLowerCase();
  const selectWhisper = WHISPER_OPTIONS.some((o) => o.value === rawWhisper)
    ? rawWhisper
    : "base";

  const saveWhisperModel = async (value: string) => {
    setWhisperError("");
    try {
      const res = await put.mutateAsync({ model: { whisper_model: value } });
      setConfig(res);
      toast.success(
        "Speech model saved - it applies from the next recording (a larger size downloads once on first use)."
      );
    } catch (err) {
      setWhisperError(err instanceof Error ? err.message : String(err));
      toast.error("Could not save the speech model.");
    }
  };

  const saveVideoFrames = async (value: number | null) => {
    setFramesError("");
    try {
      // 0 is the Auto sentinel: the engine treats absent and 0 the same, and
      // a deep-merged patch cannot delete the key outright.
      const res = await put.mutateAsync({ preview: { video_frames: value ?? 0 } });
      setConfig(res);
      toast.success(value === null ? "Video frames set to Auto." : "Video frames saved.");
    } catch (err) {
      setFramesError(err instanceof Error ? err.message : String(err));
      toast.error("Could not save video frames.");
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold">Settings</h2>
        <p className="text-sm text-text-dim">
          View and edit the engine configuration (saved to config.json on the
          backend).
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="ui-surface">
          <div className="mb-1 flex items-center gap-2 text-xs font-medium text-text-dim">
            <Cpu size={14} /> Provider
          </div>
          <div className="text-sm">{String(provider)}</div>
        </div>
        <div className="ui-surface">
          <div className="mb-1 flex items-center gap-2 text-xs font-medium text-text-dim">
            <Sparkles size={14} /> Prompt profiles
          </div>
          <div className="text-sm">
            {profileKeys.length ? profileKeys.join(", ") : "—"}
          </div>
        </div>
      </div>

      {isDesktop && (
        <div className="ui-surface">
          <div className="mb-3 text-xs font-medium text-text-dim">
            Desktop shell
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={closeToTray}
              onChange={async (e) => {
                const v = e.target.checked;
                setCloseToTray(v);
                try {
                  await desktop.invoke("set_close_to_tray", { value: v });
                  toast.success("Shell preference saved.");
                } catch (err) {
                  toast.error(String(err));
                }
              }}
            />
            Close to tray (hide window instead of quitting)
          </label>
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              className="ui-btn ui-btn-secondary"
              onClick={() => desktop.invoke("open_logs").catch((e) => toast.error(String(e)))}
            >
              <FileText size={14} /> Open logs
            </button>
            <button
              type="button"
              className="ui-btn ui-btn-secondary"
              onClick={() => desktop.invoke("open_data_folder").catch((e) => toast.error(String(e)))}
            >
              <FolderOpen size={14} /> Open data folder
            </button>
          </div>
        </div>
      )}

      <div className="ui-surface">
        <div className="mb-3 text-xs font-medium text-text-dim">Updates</div>
        {!isDesktop ? (
          <p className="text-sm text-text-dim">
            Updates are managed by the desktop app.{" "}
            <a
              className="text-accent underline"
              href="https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest"
              target="_blank"
              rel="noreferrer"
            >
              View releases
            </a>
          </p>
        ) : (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="ui-btn ui-btn-secondary"
                onClick={runUpdateCheck}
                disabled={updateState === "checking" || updateState === "downloading" || updateState === "installing"}
              >
                <RefreshCw size={14} /> Check for updates
              </button>
              {updateState === "checking" && <span className="text-xs text-text-dim">Checking…</span>}
              {updateState === "up-to-date" && <span className="text-xs text-ok">You're up to date.</span>}
            </div>
            {updateState === "available" && updateInfo && (
              <div className="rounded-md border border-border bg-bg p-3 text-sm">
                <div className="font-medium">Version {updateInfo.version} available</div>
                {updateInfo.notes && (
                  <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap text-xs text-text-dim">
                    {updateInfo.notes}
                  </pre>
                )}
                <button
                  type="button"
                  className="ui-btn ui-btn-primary mt-3"
                  onClick={installUpdate}
                >
                  <Download size={14} /> Install update
                </button>
              </div>
            )}
            {updateState === "downloading" && (
              <div className="text-sm text-text-dim">
                Downloading update… {updateProgress > 0 ? `${updateProgress} bytes` : ""}
              </div>
            )}
            {updateState === "installing" && (
              <div className="text-sm text-text-dim">Installing and relaunching…</div>
            )}
            {updateState === "error" && (
              <div className="space-y-2">
                <div className="ui-inline-error">{updateError || "Update failed."}</div>
                <button
                  type="button"
                  className="rounded-md border border-border bg-bg-elev-2 px-3 py-2 text-xs hover:bg-bg"
                  onClick={runUpdateCheck}
                >
                  Retry
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="ui-surface">
          <Tooltip label="Profile used for video and image assets" side="bottom">
            <span className="mb-1 block text-xs text-text-dim">AI profile</span>
          </Tooltip>
          <div className="text-sm font-medium">
            {String((config?.prompt_profiles as Json | undefined)?.active ?? "—")}
          </div>
        </div>
        <div className="ui-surface">
          <Tooltip label="Default filename style and length limit" side="bottom">
            <span className="mb-1 block text-xs text-text-dim">Naming</span>
          </Tooltip>
          <div className="text-sm font-medium">
            {String((config?.naming as Json | undefined)?.case_style ?? "—")}
          </div>
          <div className="mt-1 text-[11px] text-text-dim">
            Max chars: {String((config?.naming as Json | undefined)?.max_filename_chars ?? 0)}
          </div>
        </div>
        <div className="ui-surface">
          <Tooltip label="Taxonomy entries available in staging" side="bottom">
            <span className="mb-1 block text-xs text-text-dim">Categories</span>
          </Tooltip>
          <div className="text-sm font-medium">
            {Array.isArray(config?.allowed_categories) ? config.allowed_categories.length : "—"}
          </div>
        </div>
        <div className="ui-surface">
          <Tooltip label="GGUF alias currently configured for llama.cpp" side="bottom">
            <span className="mb-1 block text-xs text-text-dim">Local model</span>
          </Tooltip>
          <div className="truncate text-sm font-medium">
            {String(
              ((config?.model as Json | undefined)?.llamacpp as Json | undefined)?.gguf_name ?? "—"
            )}
          </div>
          <ManageModelsLink />
        </div>
      </div>

      <div className="ui-surface">
        <div className="mb-3 flex items-center gap-2 text-xs font-medium text-text-dim">
          <FolderOpen size={14} /> Local model folders
        </div>
        <div className="space-y-3">
          <div>
            <div className="text-xs text-text-dim">Download folder</div>
            <div className="break-all text-sm font-medium">
              {modelDir || "App default (models folder in app data)"}
            </div>
          </div>
          <div>
            <div className="mb-1 text-xs text-text-dim">Extra search folders</div>
            {scanDirs.length === 0 ? (
              <p className="text-sm text-text-dim">
                No extra folders. Models are only discovered in the download
                folder and standard llama.cpp locations.
              </p>
            ) : (
              <ul className="space-y-1">
                {scanDirs.map((dir) => (
                  <li
                    key={dir}
                    className="flex items-center justify-between gap-2 rounded-md border border-border bg-bg px-2 py-1 text-sm"
                  >
                    <span className="truncate" title={dir}>
                      {dir}
                    </span>
                    <SmallButton
                      type="button"
                      variant="danger"
                      aria-label={`Remove ${dir}`}
                      onClick={() => removeFolder(dir)}
                    >
                      Remove
                    </SmallButton>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <input
                type="text"
                aria-label="Add a model folder"
                className="min-w-0 flex-1 rounded-md border border-border bg-bg px-2 py-1.5 text-xs"
                placeholder="E:\\AI\\models"
                value={newFolder}
                onChange={(e) => setNewFolder(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addFolder();
                  }
                }}
              />
              <SmallButton
                type="button"
                variant="secondary"
                disabled={!newFolder.trim()}
                onClick={() => addFolder()}
              >
                Add
              </SmallButton>
              {isDesktop && (
                <SmallButton
                  type="button"
                  variant="secondary"
                  icon={FolderOpen}
                  onClick={pickModelFolder}
                >
                  Browse…
                </SmallButton>
              )}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <SmallButton
              type="button"
              variant="primary"
              disabled={!foldersDirty || put.isPending}
              onClick={saveFolders}
            >
              Save folders
            </SmallButton>
            {foldersDirty && <span className="text-xs text-warn">Unsaved changes</span>}
          </div>
          {foldersError && <InlineError message={foldersError} />}
        </div>
      </div>

      <div className="ui-surface">
        <div className="mb-3 flex items-center gap-2 text-xs font-medium text-text-dim">
          <Film size={14} /> Video analysis
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="video-frames" className="text-sm">
            Video frames per video
          </label>
          <select
            id="video-frames"
            className="rounded-md border border-border bg-bg px-2 py-1 text-sm"
            value={selectFrames}
            disabled={put.isPending}
            onChange={(e) =>
              void saveVideoFrames(e.target.value === "auto" ? null : Number(e.target.value))
            }
          >
            <option value="auto">
              Auto{suggestedFrames !== null ? ` (${suggestedFrames} for your PC)` : ""}
            </option>
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          <span className="text-xs text-text-dim">
            {effectiveFrames === 1 ? "frame" : "frames"} sent to the model per video
            {explicitFrames === null ? " (auto)" : ""}
          </span>
        </div>
        {suggestedFrames !== null && hardwareGb !== null && (
          <p className="mt-2 text-[11px] text-text-dim">
            {hardware?.gpus?.length
              ? `Your GPU has ${hardwareGb.toFixed(1)} GB`
              : `Your machine has ${hardwareGb.toFixed(1)} GB RAM (no GPU detected)`}{" "}
            - {suggestedFrames} {suggestedFrames === 1 ? "frame" : "frames"} balances detail and
            speed; more frames cost more time. Auto follows this suggestion, and picking a number
            overrides it. More frames help when the content changes quickly (effects, short
            clips); they rarely change the name of ordinary footage.
          </p>
        )}
        {framesError && <InlineError message={framesError} />}
      </div>

      <div className="ui-surface">
        <div className="mb-3 flex items-center gap-2 text-xs font-medium text-text-dim">
          <Mic size={14} /> Speech-to-text (audio recordings)
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="whisper-model" className="text-sm">
            Whisper model size
          </label>
          <select
            id="whisper-model"
            className="rounded-md border border-border bg-bg px-2 py-1 text-sm"
            value={selectWhisper}
            disabled={put.isPending}
            onChange={(e) => void saveWhisperModel(e.target.value)}
          >
            {WHISPER_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <p className="mt-2 text-[11px] text-text-dim">
          Recordings are turned into text with this model before they are named.
          Base is fine for English. For Urdu and other non-English speech, Small or
          Medium is usually much more accurate - it is slower and downloads once,
          on first use. Changing this takes effect from the next recording; no
          restart is needed. If a recording is transcribed from non-English speech
          with a small model, its row in Staging gets a Review badge saying so.
        </p>
        {whisperError && <InlineError message={whisperError} />}
      </div>

      <details className="ui-surface">
        <summary className="cursor-pointer text-xs font-medium text-text-dim">
          Advanced: raw config (JSON)
        </summary>
        <div className="mt-3">
          <textarea
            aria-label="Raw config JSON"
            className="h-80 w-full rounded-md border border-border bg-bg px-3 py-2 font-mono text-xs"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setDirty(true);
            }}
          />
          <div className="mt-3 flex items-center gap-2">
            <button
              className="ui-btn ui-btn-primary"
              onClick={save}
              disabled={put.isPending || !dirty}
            >
              <Save size={16} /> Save config
            </button>
            <button className="ui-btn ui-btn-secondary" onClick={reload}>
              <RefreshCw size={14} /> Reload
            </button>
            <button
              className="ui-btn ui-btn-secondary"
              onClick={async () => {
                try {
                  const data = await getDiagnostics();
                  await navigator.clipboard.writeText(JSON.stringify(data, null, 2));
                  toast.success("Diagnostics copied - paste it into your bug report.");
                } catch (err) {
                  toast.error(`Could not copy diagnostics: ${String(err)}`);
                }
              }}
            >
              Copy diagnostics
            </button>
            {dirty && (
              <span className="text-xs text-warn">Unsaved changes</span>
            )}
          </div>
        </div>
      </details>

      <ConfirmDialog
        open={showInstallConfirm}
        title="Install update while busy?"
        description="An operation is still running. Installing the update may interrupt it."
        confirmLabel="Install anyway"
        danger
        onConfirm={() => {
          setShowInstallConfirm(false);
          void proceedInstall();
        }}
        onCancel={() => setShowInstallConfirm(false)}
      />
    </div>
  );
}
