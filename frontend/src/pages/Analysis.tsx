import { PageHeader } from "../components/PageHeader";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useDropzone } from "react-dropzone";
import { motion } from "framer-motion";
import {
  Check,
  Clock,
  FolderOpen,
  Play,
  Square,
  UploadCloud,
  X,
  Settings2,
  Sparkles,
} from "lucide-react";
import {
  browseFolder,
  connectAnalysisWS,
  getAnalysisToken,
  getStaging,
  loadSession,
  type AnalysisWSController,
  type AnalysisParams,
  type BrowseEntry,
} from "../api/client";
import { useEnvironment, useSessions } from "../hooks/api";
import { openSetup } from "../utils/openSetup";
import { useStore, useToast, type AnalysisSettings } from "../store";
import { desktop, isDesktop } from "../desktop";
import DirectoryPicker, {
  readRecentDirs,
  recordRecentDir,
  type RecentDir,
} from "../components/DirectoryPicker";
import { relativeTime, relativeFromIso } from "../utils/relativeTime";
import { middleTruncate } from "../utils/middleTruncate";
import {
  basename,
  estimateRemainingMs,
  forgetFileStatus,
  formatEta,
  initialFileStatus,
  markFileStatus,
  mergeLiveResult,
  sessionKey,
  type AnalyzedAsset,
  type FileStatus,
  type LiveResult,
} from "../utils/analysisResults";
import { Tooltip } from "../components/Tooltip";
import { Spinner } from "../components/Skeleton";

const FALLBACK_PROFILES = ["general_broll", "cinematography", "motion_overlays"];

const CASE_STYLES = [
  "snake_case",
  "camelCase",
  "kebab-case",
  "pascal_case",
  "lowercase",
  "title_case",
  "original",
];

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "ar", label: "Arabic" },
  { value: "fr", label: "French" },
  { value: "es", label: "Spanish" },
  { value: "de", label: "German" },
  { value: "ja", label: "Japanese" },
  { value: "zh", label: "Chinese" },
  { value: "auto", label: "Auto-detect" },
];

interface ProgressState {
  running: boolean;
  processed: number;
  total: number;
  log: string[];
  status: string;
}

const INITIAL_PROGRESS: ProgressState = {
  running: false,
  processed: 0,
  total: 0,
  log: [],
  status: "",
};

const ANALYSIS_STEPS = [
  { label: "Add media", statuses: [""] },
  { label: "Extract", statuses: ["starting", "extracting"] },
  { label: "Analyze", statuses: ["analyzing"] },
  { label: "Review & commit", statuses: ["complete"] },
];

function stepIndexFor(status: string): number {
  // A failed or cancelled run has no truthful "current" step: the error came
  // from an unknown phase, so leave the strip neutral and let the log explain.
  if (status === "error" || status === "cancelled") return -1;
  const found = ANALYSIS_STEPS.findIndex((step) => step.statuses.includes(status));
  return found < 0 ? 0 : found;
}

function profileOptions(config: Record<string, unknown> | null): {
  value: string;
  label: string;
}[] {
  const pp = (config?.prompt_profiles as
    | { profiles?: Record<string, { label?: string }> }
    | undefined)?.profiles;
  const keys = pp ? Object.keys(pp) : [];
  if (keys.length === 0) {
    return FALLBACK_PROFILES.map((p) => ({ value: p, label: p }));
  }
  return keys.map((k) => ({ value: k, label: pp?.[k]?.label ?? k }));
}

function autoRouteEnabled(config: Record<string, unknown> | null): boolean {
  const pp = config?.prompt_profiles as { auto_route?: boolean } | undefined;
  return pp?.auto_route !== false;
}

export default function Analysis() {
  const navigate = useNavigate();
  const toast = useToast();
  const config = useStore((s) => s.config);
  const setStaged = useStore((s) => s.setStaged);
  const incomingPaths = useStore((s) => s.incomingPaths);
  const pushIncomingPaths = useStore((s) => s.pushIncomingPaths);
  const clearIncomingPaths = useStore((s) => s.clearIncomingPaths);
  const analysisSettings = useStore((s) => s.analysisSettings);
  const setAnalysisSettings = useStore((s) => s.setAnalysisSettings);
  const staged = useStore((s) => s.staged);
  const sessionsQuery = useSessions();
  const latestSession = (() => {
    const list = [...(sessionsQuery.data?.sessions ?? [])];
    list.sort((a, b) => {
      const ta = Date.parse(String(a.created ?? a.modified ?? ""));
      const tb = Date.parse(String(b.created ?? b.modified ?? ""));
      return (Number.isNaN(tb) ? 0 : tb) - (Number.isNaN(ta) ? 0 : ta);
    });
    return list[0];
  })();

  const restoreLatestSession = async () => {
    if (!latestSession) return;
    const id = sessionKey(latestSession);
    if (!id) {
      toast.error(
        "That saved session has no identifier. Open Sessions from the sidebar to pick another."
      );
      return;
    }
    try {
      const res = await loadSession(id);
      toast.success(`Session restored: ${res.asset_count} assets.`);
      navigate("/staging");
    } catch (err) {
      toast.error(
        `Could not restore that session. Open Sessions from the sidebar to retry. (${String(err)})`
      );
    }
  };

  const wsRef = useRef<AnalysisWSController | null>(null);

  const [files, setFiles] = useState<string[]>([]);
  const filesRef = useRef<string[]>([]);

  useEffect(() => {
    filesRef.current = files;
  }, [files]);

  const addFiles = useCallback(
    (paths: string[]) => {
      const clean = paths.filter(Boolean);
      if (!clean.length) return;
      // Every add path (drag/drop, native pickers, second-instance, folder
      // picker) funnels here - record parent folders as recents.
      [...new Set(clean.map((p) => p.split(/[\\/]/).slice(0, -1).join("\\")).filter(Boolean))].forEach(
        (dir) => recordRecentDir(dir),
      );
      const unique = Array.from(new Set([...filesRef.current, ...clean]));
      const added = unique.length - filesRef.current.length;
      filesRef.current = unique;
      setFiles(unique);
      if (added > 0) {
        toast.success(`${added} file${added === 1 ? "" : "s"} added`);
      }
    },
    [toast]
  );

  // Browsers cannot expose real dropped-file paths, so the Files dropzone is
  // a dead end there: default to Recent (if any) or Folder instead.
  const [source, setSource] = useState<"files" | "folder" | "recent">(() =>
    !isDesktop ? (readRecentDirs().length ? "recent" : "folder") : "files",
  );
  const [pendingRecent, setPendingRecent] = useState<{
    path: string;
    count: number;
    files: string[];
  } | null>(null);
  const [recentDirs, setRecentDirs] = useState<RecentDir[]>(() => readRecentDirs());

  const addRecentFolder = useCallback(
    async (dir: string) => {
      try {
        const res = await browseFolder(dir, { limit: 2000 });
        const media = res.files.filter((f) => f.is_media).map((f) => f.path);
        if (media.length) {
          // Confirm before adding a whole folder (count first, no surprises).
          setPendingRecent({ path: dir, count: res.total_files ?? media.length, files: media });
        } else {
          toast.info("No media files in that folder.");
        }
      } catch (err) {
        toast.error(
          `Could not open that folder. Check it still exists, then pick it again. (${String(err)})`
        );
      }
    },
    [toast]
  );

  // Consume paths pushed by the desktop shell (drag/drop, second instance).
  useEffect(() => {
    if (!incomingPaths.length) return;
    addFiles(incomingPaths);
    clearIncomingPaths();
  }, [incomingPaths, clearIncomingPaths, addFiles]);

  // Keep the "last run" line honest: read the current staging set once.
  useEffect(() => {
    getStaging()
      .then((res) => setStaged(res.assets))
      .catch(() => {
        /* the line simply stays hidden */
      });
  }, [setStaged]);
  const envQuery = useEnvironment();
  // File-kind classification from the SAME config extension lists the
  // engine uses (no duplicated hard-coded lists).
  const classifyFile = (path: string): "visual" | "audio" | "spreadsheet" | "document" => {
    const m = path.toLowerCase().match(/(\.[a-z0-9]+)$/);
    const ext = m ? m[1] : "";
    const setOf = (key: string) =>
      new Set(((config?.[key] as string[]) ?? []).map((e) => String(e).toLowerCase()));
    if (setOf("video_extensions").has(ext) || setOf("image_extensions").has(ext)) return "visual";
    if (setOf("audio_extensions").has(ext)) return "audio";
    if (ext === ".xlsx" || ext === ".csv") return "spreadsheet";
    return "document";
  };
  const [profile, setProfile] = useState<string>(() => {
    try {
      return localStorage.getItem("amr:analysis-profile") ?? "";
    } catch {
      return "";
    }
  });
  useEffect(() => {
    try {
      if (profile) localStorage.setItem("amr:analysis-profile", profile);
      else localStorage.removeItem("amr:analysis-profile");
    } catch {
      /* storage unavailable: profile choice stays in memory */
    }
  }, [profile]);
  const [showSettings, setShowSettings] = useState<boolean>(() => {
    try {
      return localStorage.getItem("amr:show-advanced") === "1";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem("amr:show-advanced", showSettings ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, [showSettings]);
  // Rendering caps (DESIGN.md rule 11): huge folders must not put every
  // row/card in the DOM. "Show all" expands on demand.
  const [showAllFiles, setShowAllFiles] = useState(false);
  const [showAllResults, setShowAllResults] = useState(false);
  const [showOptions, setShowOptions] = useState<boolean>(() => {
    try {
      return localStorage.getItem("amr:show-options") === "1";
    } catch {
      return false;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem("amr:show-options", showOptions ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, [showOptions]);
  const [progress, setProgress] = useState<ProgressState>(INITIAL_PROGRESS);
  const [results, setResults] = useState<Record<string, LiveResult>>({});
  const [completedCount, setCompletedCount] = useState(0);
  const [fileStatus, setFileStatus] = useState<Record<string, FileStatus>>({});
  // Disconnect recovery state: the socket is never silently re-opened with
  // the file list (that would start a second run). Instead we probe
  // GET /staging for THIS run's id (see probeRun below).
  const [lostCheck, setLostCheck] = useState<{
    phase: "checking" | "unconfirmed" | null;
    runId: string | null;
  }>({ phase: null, runId: null });
  const runIdRef = useRef<string | null>(null);
  const lastSeqRef = useRef(0);
  const resumeAttemptsRef = useRef(0);
  const runStartedAtRef = useRef<number>(0);
  const failedCountRef = useRef(0);
  const [cancelRequested, setCancelRequested] = useState(false);
  const logRef = useRef<HTMLDivElement>(null);

  // Whether the run ended with a clean terminal event (complete / cancelled).
  // Used to suppress reconnection once the job is truly finished.
  const cleanEndRef = useRef(false);
  const lastParamsRef = useRef<AnalysisParams | null>(null);

  const options = profileOptions(config as Record<string, unknown> | null);
  const activeProfile = profile || options[0]?.value || "";

  const onDrop = useCallback(
    (accepted: File[]) => {
      const paths = accepted
        .map((f) => (f as File & { path?: string }).path)
        .filter((p): p is string => Boolean(p));
      if (paths.length === 0) {
        // Browser builds do not expose filesystem paths; use the folder browser
        // (or the native pickers in desktop mode) instead of drag-and-drop.
        if (!isDesktop) {
          toast.info(
            "Drag-and-drop is only available in the desktop app. Use the folder browser below to add files."
          );
        }
        return;
      }
      addFiles(paths);
    },
    [addFiles, isDesktop, toast]
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    noClick: isDesktop,
  });

  const addFromBrowse = (entry: BrowseEntry) => {
    if (!entry.is_media) return;
    addFiles([entry.path]);
  };

  const removeFile = (f: string) => {
    setFiles((prev) => prev.filter((x) => x !== f));
    setFileStatus((prev) => forgetFileStatus(prev, f));
  };

  const patch = (p: Partial<AnalysisSettings>) => setAnalysisSettings(p);

  // Recover a run whose socket dropped by probing GET /staging for THIS
  // run's id (published per asset by the server). Never re-opens the socket
  // with the file list - that would start a second run. Polls at
  // 0/2/5/10s; a still-running or unmatched run ends "unconfirmed" with
  // Check again / Re-run actions instead of a pretend reconnect.
  const probeRun = useCallback(
    async (runId: string | null) => {
      for (const delay of [0, 2000, 3000, 5000]) {
        if (delay) await new Promise((r) => setTimeout(r, delay));
        if (runIdRef.current !== runId || cleanEndRef.current) return;
        try {
          const res = await getStaging();
          const run = res.run;
          if (!run || (runId && run.id !== runId)) continue;
          if (run.status === "running") continue;
          cleanEndRef.current = true;
          setLostCheck({ phase: null, runId });
          setStaged(res.assets);
          setResults((prev) => res.assets.reduce(mergeLiveResult, prev));
          if (run.status === "complete") {
            setCompletedCount(res.assets.length);
            setProgress((p) => ({
              ...p,
              running: false,
              status: "complete",
              processed: run.processed,
              total: run.total,
              log: [...p.log, `✓ recovered — ${res.assets.length} assets`],
            }));
            toast.success(
              `${res.assets.length} asset${res.assets.length === 1 ? "" : "s"} recovered and ready for review.`,
            );
          } else if (run.status === "cancelled") {
            setCompletedCount(res.assets.length);
            setProgress((p) => ({
              ...p,
              running: false,
              status: "cancelled",
              processed: run.processed,
              total: run.total,
              log: [
                ...p.log,
                `Stopped — ${res.assets.length} kept, ${run.total - res.assets.length} not started`,
              ],
            }));
            toast.info("Analysis stopped - kept assets are in Staging.");
          } else {
            const firstError = run.errors?.[0]?.error;
            setProgress((p) => ({
              ...p,
              running: false,
              status: "error",
              processed: run.processed,
              total: run.total,
              log: [...p.log, `✗ analysis failed${firstError ? `: ${firstError}` : ""}`],
            }));
            toast.error(`Analysis failed${firstError ? `: ${firstError}` : ""}`);
          }
          return;
        } catch {
          /* backend briefly unreachable during the probe: keep polling */
        }
      }
      if (runIdRef.current !== runId || cleanEndRef.current) return;
      setLostCheck({ phase: "unconfirmed", runId });
      setProgress((p) => ({
        ...p,
        running: false,
        status: "error",
        log: [
          ...p.log,
          "✗ connection lost - could not confirm the run. Check Staging in a minute, or re-run.",
        ],
      }));
    },
    [setStaged, toast],
  );

  function openConnection(params: AnalysisParams) {
    getAnalysisToken()
      .then((token) => {
        wsRef.current = connectAnalysisWS(params, {
      onEvent: (type, data) => {
        // Replay de-duplication: resumed sockets re-send events after our
        // last seq, so anything at or below it was already handled. A seq
        // advancing also proves the socket is healthy again.
        const seq = typeof data.seq === "number" ? data.seq : null;
        if (seq !== null) {
          if (seq <= lastSeqRef.current) return;
          lastSeqRef.current = seq;
          resumeAttemptsRef.current = 0;
        }
        if (
          typeof data.run_id === "string" &&
          runIdRef.current &&
          data.run_id !== runIdRef.current
        ) {
          return;
        }
        if (type === "run_started") {
          runIdRef.current = typeof data.run_id === "string" ? data.run_id : null;
          setLostCheck({ phase: null, runId: null });
          setCancelRequested(false);
          setProgress((p) => ({
            ...p,
            total: Number(data.total ?? p.total),
            status: "analyzing",
          }));
        } else if (type === "extraction_progress") {
          setProgress((p) => ({
            ...p,
            total: Number(data.total ?? p.total),
            processed: Number(data.processed ?? 0),
            status: "extracting",
          }));
        } else if (type === "asset_started") {
          const startedPath = String(data.path ?? data.name ?? "");
          if (startedPath) {
            setFileStatus((prev) => markFileStatus(prev, startedPath, "analysing"));
          }
        } else if (type === "asset_analyzed") {
          const asset = data.asset as AnalyzedAsset | undefined;
          const name = asset?.original_name;
          const path = asset?.original_path;
          if (asset && path) {
            setResults((prev) => mergeLiveResult(prev, asset));
            setFileStatus((prev) => markFileStatus(prev, path, "done"));
          }
          setProgress((p) => ({
            ...p,
            processed: Number(data.index ?? p.processed),
            total: Number(data.total ?? p.total),
            status: "analyzing",
            log: [...p.log, `✓ analyzed ${name ?? "asset"}`],
          }));
        } else if (type === "asset_error") {
          const failedName = String(
            data.path ?? data.name ?? "asset"
          );
          failedCountRef.current += 1;
          setFileStatus((prev) => markFileStatus(prev, failedName, "failed"));
          setProgress((p) => ({
            ...p,
            // Progress advances on failures too - the bar must not freeze
            // when early files fail.
            processed: Math.max(p.processed, Number(data.index ?? p.processed)),
            total: Number(data.total ?? p.total),
            log: [
              ...p.log,
              `✗ ${failedName}: ${String(data.error ?? "error")}`,
            ],
          }));
        } else if (type === "complete") {
          // Clean terminal event. Cancelled runs never reach here (server
          // emits only cancelled), so a success toast is truthful.
          cleanEndRef.current = true;
          setLostCheck({ phase: null, runId: null });
          const count = Number(data.count ?? 0);
          const failed = Number(data.failed ?? failedCountRef.current);
          setCompletedCount(count);
          setProgress((p) => ({
            ...p,
            running: false,
            status: "complete",
            processed: Number(data.total ?? p.total),
            log: [
              ...p.log,
              count > 0
                ? `✓ complete — ${count} asset(s)${failed > 0 ? `, ${failed} failed` : ""}`
                : "✗ complete — no assets were analyzed. Check the log above for errors.",
            ],
          }));
          if (count > 0) {
            // Stay on Analysis so the result cards and the completion row are
            // visible; Review and Commit are one click away from there.
            getStaging()
              .then((res) => setStaged(res.assets))
              .catch(() => {
                /* the completion row still offers both next steps */
              });
            if (failed > 0) {
              toast.info(
                `${count} asset${count === 1 ? "" : "s"} analysed, ${failed} failed - see the log.`
              );
            } else {
              toast.success(
                `${count} asset${count === 1 ? "" : "s"} analysed and ready for review.`
              );
            }
          } else {
            toast.error(
              "Analysis finished with 0 assets. Check the progress log for errors (missing AI server, extraction failures), then re-run."
            );
          }
        } else if (type === "cancelled") {
          cleanEndRef.current = true;
          setLostCheck({ phase: null, runId: null });
          const kept = Number(data.kept ?? completedCount);
          const total = Number(data.total ?? 0);
          const notStarted = Math.max(0, total - kept - failedCountRef.current);
          setProgress((p) => ({
            ...p,
            running: false,
            status: "cancelled",
            processed: kept + failedCountRef.current,
            total: total || p.total,
            log: [
              ...p.log,
              `Stopped — ${kept} kept, ${failedCountRef.current} failed, ${notStarted} not started`,
            ],
          }));
          toast.info(`Analysis stopped - ${kept} file(s) kept in Staging.`);
        } else if (type === "resync_required") {
          // Some buffered progress expired (or the run is gone): sync the
          // authoritative staging snapshot, then let the probe finish the
          // story unless the run is still live on this socket.
          setLostCheck({ phase: null, runId: runIdRef.current });
          setProgress((p) => ({
            ...p,
            log: [...p.log, "⚠ some progress messages expired - syncing staging…"],
          }));
          void getStaging()
            .then((res) => {
              if (!res.run || !runIdRef.current || res.run.id === runIdRef.current) {
                setStaged(res.assets);
                setResults((prev) => res.assets.reduce(mergeLiveResult, prev));
              }
            })
            .catch(() => {
              /* probeRun below surfaces the persistent failure */
            });
          const runStatus = typeof data.run_status === "string" ? data.run_status : "";
          if (runStatus !== "running") void probeRun(runIdRef.current);
        } else if (type === "error") {
          cleanEndRef.current = true;
          setLostCheck({ phase: null, runId: null });
          setProgress((p) => ({
            ...p,
            running: false,
            status: "error",
            log: [...p.log, `⚠ ${String(data.detail ?? "error")}`],
          }));
          toast.error(String(data.detail ?? "Analysis error"));
        }
      },
      onError: () => {
        // The recovery decision lives in onClose (which always fires after a
        // socket error) so we don't double-handle here. Just log it.
        setProgress((p) => ({
          ...p,
          log: [...p.log, "⚠ WebSocket error"],
        }));
      },
      onClose: () => {
        // Never re-open the socket with the file list: that would start a
        // second run. First try a resume socket (run_id + last seq) so the
        // server replays what was missed; if resumes keep failing, fall
        // back to probing GET /staging for THIS run's id (see probeRun).
        // A clean terminal event means done.
        if (cleanEndRef.current) return;
        const runId = runIdRef.current;
        setLostCheck({ phase: "checking", runId });
        if (runId && resumeAttemptsRef.current < 3) {
          resumeAttemptsRef.current += 1;
          const attempt = resumeAttemptsRef.current;
          const delay = [500, 1500, 4000][attempt - 1] ?? 4000;
          setProgress((p) => ({
            ...p,
            log: [...p.log, "⚠ connection lost - reconnecting to catch up…"],
          }));
          window.setTimeout(() => {
            if (!cleanEndRef.current && runIdRef.current === runId) {
              resumeConnection(runId, lastSeqRef.current);
            }
          }, delay);
          return;
        }
        setProgress((p) => ({
          ...p,
          log: [
            ...p.log,
            "⚠ connection lost - checking whether analysis finished on this computer…",
          ],
        }));
        void probeRun(runId);
      },
        }, token);
      })
      .catch(() => {
        if (params.resume) {
          // Resume could not even connect: the staging probe is the fallback.
          void probeRun(runIdRef.current);
          return;
        }
        setProgress((p) => ({
          ...p,
          running: false,
          status: "error",
          log: [...p.log, "⚠ failed to start the analysis connection"],
        }));
        toast.error(
          "Failed to start the analysis connection. Check that the backend is running, then try again."
        );
      });
  }

  function startConnection() {
    const params = lastParamsRef.current;
    if (params) openConnection(params);
  }

  function resumeConnection(runId: string, afterSeq: number) {
    openConnection({ files: [], resume: { run_id: runId, after_seq: afterSeq } });
  }

  const getRunBlockReason = (runFiles: string[]): string | null => {
    const env = envQuery.data;
    if (envQuery.isLoading || !env) return "Checking that AI is ready…";
    if (!env.ffmpeg || !env.exiftool) return "Missing media tools (FFmpeg / ExifTool).";
    if (!env.llamacpp_running) return "AI server isn't running.";
    // Profile-aware model gate: visual files need a vision model; a
    // text-only run (documents/spreadsheets/audio) can use a text model.
    const needsVision = runFiles.some((f) => classifyFile(f) === "visual");
    if (needsVision && !env.model_available) return "No AI model downloaded yet.";
    if (!needsVision && runFiles.length > 0 && !env.model_available && !env.text_model_available)
      return "No AI model downloaded yet.";
    if (runFiles.length === 0) return "Add files to run analysis.";
    return null;
  };

  const startRun = (runFiles: string[]) => {
    const blockReason = getRunBlockReason(runFiles);
    if (blockReason) {
      toast.error(blockReason);
      return;
    }
    const settings: Record<string, unknown> = { ...analysisSettings };
    lastParamsRef.current = {
      files: runFiles,
      profile: activeProfile,
      settings,
    };
    cleanEndRef.current = false;
    runIdRef.current = null;
    lastSeqRef.current = 0;
    resumeAttemptsRef.current = 0;
    runStartedAtRef.current = Date.now();
    failedCountRef.current = 0;
    setCancelRequested(false);
    setLostCheck({ phase: null, runId: null });
    setResults({});
    setCompletedCount(0);
    setFileStatus(initialFileStatus(runFiles));
    setProgress({
      running: true,
      processed: 0,
      total: runFiles.length,
      log: [`Connecting to analysis stream for ${runFiles.length} file(s)...`],
      status: "starting",
    });
    startConnection();
  };

  const runAnalysis = () => startRun(files);

  const failedFiles = files.filter((f) => fileStatus[f] === "failed");
  const rerunFailed = () => {
    if (failedFiles.length === 0) return;
    setFiles(failedFiles);
    startRun(failedFiles);
  };

  const runBlockReason = getRunBlockReason(files);
  const aiBlocked =
    runBlockReason !== null &&
    runBlockReason !== "Add files to run analysis." &&
    runBlockReason !== "Checking that AI is ready…";
  const onOpenSetup = async () => {
    try {
      await openSetup(navigate);
    } catch (err) {
      toast.error(`Could not start setup: ${String(err)}`);
    }
  };

  const getStagingThenNavigate = async (target = "/staging") => {
    try {
      const res = await getStaging();
      setStaged(res.assets);
      navigate(target);
    } catch (err) {
      toast.error(
        `Failed to load staging. Open the Staging page from the sidebar to retry. (${String(err)})`
      );
    }
  };

  const cancel = () => {
    if (cancelRequested) return;
    setCancelRequested(true);
    wsRef.current?.cancel();
    const current = files.find((f) => fileStatus[f] === "analysing");
    toast.info(
      current
        ? `Stopping after this file finishes - ${basename(current)} is still being analysed; everything finished so far stays in Staging.`
        : "Stopping after the current file finishes - completed files stay in Staging.",
    );
  };

  // Allow the global Ctrl/Cmd+Enter shortcut (registered in App) to run the
  // exact same pipeline as the Run button.
  useEffect(() => {
    // Pages stay mounted (hidden) under keep-alive; only run from Analysis.
    const handler = () => {
      if (window.location.pathname !== "/analysis") return;
      runAnalysis();
    };
    window.addEventListener("amr:run-analysis", handler);
    return () => window.removeEventListener("amr:run-analysis", handler);
  }, [runAnalysis]);

  const profileSummary = useMemo(() => {
    if (!files.length) return null;
    const auto = autoRouteEnabled(config as Record<string, unknown> | null);
    const counts = new Map<string, number>();
    for (const f of files) {
      const kind = classifyFile(f);
      const key = !auto
        ? activeProfile
        : kind === "visual"
          ? activeProfile
          : kind === "audio"
            ? "audio_naming"
            : kind === "spreadsheet"
              ? "spreadsheet_naming"
              : "document_naming";
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .map(([key, n]) => `${options.find((o) => o.value === key)?.label ?? key} (${n})`)
      .join(" · ");
  }, [files, config, activeProfile, options]); // eslint-disable-line react-hooks/exhaustive-deps

  const pct =
    progress.total > 0
      ? Math.round((progress.processed / progress.total) * 100)
      : 0;

  // Keep the newest log lines visible during a run.
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [progress.log]);

  return (
    <div className="space-y-4">
      <PageHeader
        icon={UploadCloud}
        title="Analysis Wizard"
        description="Add media, choose an AI profile and settings, then run the pipeline."
      />

      {staged.length > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-bg-elev px-4 py-2.5 text-xs">
          <span className="text-text-dim">
            Last run:{" "}
            <span className="font-semibold text-text">
              {staged.length} asset{staged.length === 1 ? "" : "s"}
            </span>{" "}
            waiting for review.
          </span>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            onClick={() => getStagingThenNavigate()}
          >
            Review &amp; commit
          </button>
        </div>
      ) : latestSession ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-bg-elev px-4 py-2.5 text-xs">
          <span className="text-text-dim">
            Last saved session:{" "}
            <span className="font-semibold text-text">
              {relativeFromIso(
                String(latestSession.created ?? latestSession.modified ?? "")
              ) ||
                sessionKey(latestSession) ||
                "saved session"}
            </span>
          </span>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            onClick={restoreLatestSession}
          >
            Restore
          </button>
        </div>
      ) : null}

      {/* Step 1: sources */}
      <div className="ui-surface">
        <div className="mb-3 flex items-center gap-2 text-sm font-medium">
          <UploadCloud size={16} className="text-accent" />
          1 · Add media
        </div>
        <div className="mb-3 inline-flex rounded-lg border border-border bg-bg p-1" role="group" aria-label="Media source">
          {([
            ["files", "Files", UploadCloud],
            ["folder", "Folder", FolderOpen],
            ["recent", "Recent", Clock],
          ] as const)
            .filter(([key]) => isDesktop || key !== "files")
            .map(([key, label, Icon]) => (
            <button
              key={key}
              type="button"
              aria-pressed={source === key}
              onClick={() => {
                if (key === "recent") setRecentDirs(readRecentDirs());
                setSource(key);
              }}
              className={`ui-btn ${source === key ? "ui-btn-primary" : "ui-btn-secondary"}`}
            >
              <Icon size={14} /> {label}
            </button>
          ))}
        </div>
        {isDesktop && (
        <div
          {...getRootProps()}
        onClick={async () => {
          // In the desktop shell the hidden browser input cannot expose real
          // paths, so route clicks to the native picker instead.
          if (isDesktop && !isDragActive) {
            const picked = await desktop.pickFiles();
            if (picked.length) addFiles(picked);
          }
        }}
          className={`ui-dropzone cursor-pointer text-center transition-colors ${
            isDragActive ? "ui-dropzone-active" : ""
          }`}
        >
          <input {...getInputProps()} />
          <span className="ui-dropzone-icon">
            <UploadCloud size={26} />
          </span>
          <p className="mt-3 text-sm font-medium text-text">
            {isDragActive
              ? "Drop files here"
              : isDesktop
              ? "Drag & drop files here, or click to browse"
              : "Drag & drop is desktop-only - use the folder browser below"}
          </p>
          <p className="mt-1 text-xs text-text-dim">
            For server-host files, use the Folder tab.
          </p>
          {files.length > 0 && (
            <span className="mt-3 inline-flex items-center rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] font-semibold text-accent">
              {files.length} file{files.length === 1 ? "" : "s"} ready
            </span>
          )}
        </div>
        )}

        {isDesktop && (
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              className="rounded-md border border-border bg-bg-elev-2 px-3 py-1.5 text-xs hover:bg-bg-elev"
              onClick={async () => {
                const picked = await desktop.pickFiles();
                if (picked.length) {
                  addFiles(picked);
                }
              }}
            >
              Choose files
            </button>
            <button
              type="button"
              className="rounded-md border border-border bg-bg-elev-2 px-3 py-1.5 text-xs hover:bg-bg-elev"
              onClick={async () => {
                try {
                  const picked = await desktop.pickFolder();
                  if (!picked) return;
                  const res = await browseFolder(picked, { limit: 2000 });
                  const media = res.files.filter((f) => f.is_media).map((f) => f.path);
                  if (!media.length) {
                    toast.info("No media files in that folder.");
                    return;
                  }
                  if (res.truncated) {
                    toast.info(
                      `That folder is large - added the first ${media.length} of ${res.total_files ?? media.length} media files. Use the Folder tab search for the rest.`,
                    );
                  }
                  addFiles(media);
                } catch (err) {
                  toast.error(`Could not open that folder: ${String(err)}`);
                }
              }}
            >
              Choose folder
            </button>
          </div>
        )}

        {source === "folder" && (
          <div className="mt-4">
            <DirectoryPicker
              onAddFile={addFromBrowse}
              onAddFiles={(entries) => addFiles(entries.map((e) => e.path))}
            />
          </div>
        )}

        {source === "recent" && (
          <div className="mt-3 rounded-md border border-border bg-bg p-2">
            {recentDirs.length ? (
              <ul className="space-y-1">
                {recentDirs.slice(0, 8).map((dir) => (
                  <li key={dir.path}>
                    <button
                      type="button"
                      className="ui-btn ui-btn-secondary w-full justify-start text-left text-xs"
                      onClick={() => addRecentFolder(dir.path)}
                      title={dir.path}
                    >
                      <Clock size={13} />
                      <span className="truncate">{dir.path}</span>
                      {relativeTime(dir.at) && (
                        <span className="shrink-0 text-[10px] text-text-dim/70">
                          {relativeTime(dir.at)}
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="flex flex-wrap items-center gap-2 p-2 text-xs text-text-dim">
                No recent folders yet.
                <button
                  type="button"
                  className="ui-btn ui-btn-secondary"
                  onClick={() => setSource("folder")}
                >
                  Open folder browser
                </button>
              </p>
            )}
            {pendingRecent && (
              <div className="mt-2 flex flex-wrap items-center gap-2 rounded-md border border-accent/40 bg-accent/10 px-3 py-2 text-xs">
                <span>
                  Add {pendingRecent.count} media file{pendingRecent.count === 1 ? "" : "s"} from{" "}
                  <span title={pendingRecent.path}>{middleTruncate(pendingRecent.path)}</span>
                  {pendingRecent.files.length < pendingRecent.count &&
                    ` (first ${pendingRecent.files.length} shown here)`}
                  ?
                </span>
                <button
                  type="button"
                  className="ui-btn ui-btn-primary"
                  style={{ padding: "4px 10px" }}
                  onClick={() => {
                    addFiles(pendingRecent.files);
                    setPendingRecent(null);
                  }}
                >
                  Add all
                </button>
                <button
                  type="button"
                  className="ui-btn ui-btn-secondary"
                  style={{ padding: "4px 10px" }}
                  onClick={() => setPendingRecent(null)}
                >
                  Cancel
                </button>
              </div>
            )}
          </div>
        )}

        {files.length > 0 && (
          <div className="mt-3">
            <div className="mb-1 flex items-center justify-between text-xs text-text-dim">
              <span>{files.length} file(s) selected</span>
              <button
                type="button"
                className="text-accent hover:underline"
                disabled={progress.running}
                onClick={() => {
                  setFiles([]);
                  setFileStatus({});
                  setShowAllFiles(false);
                }}
              >
                Clear all
              </button>
            </div>
            <ul className="max-h-40 space-y-1 overflow-auto rounded-md border border-border bg-bg p-2">
              {(showAllFiles ? files : files.slice(0, 500)).map((f) => {
                const status = fileStatus[f];
                return (
                <li
                  key={f}
                  className="flex items-center gap-2 rounded px-2 py-1 text-xs hover:bg-bg-elev-2"
                >
                  <FolderOpen size={13} className="shrink-0 text-text-dim" />
                  <span className="flex-1 truncate" dir="auto" title={f}>{f}</span>
                  {status && (
                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                        status === "done"
                          ? "bg-ok/15 text-ok"
                          : status === "failed"
                            ? "bg-danger/15 text-danger"
                            : status === "analysing"
                              ? "bg-accent/15 text-accent"
                              : "bg-bg-elev-2 text-text-dim"
                      }`}
                    >
                      {status === "analysing" && <Spinner size={10} />}
                      {status === "done"
                        ? "Done"
                        : status === "failed"
                          ? "Failed"
                          : status === "analysing"
                            ? "Analysing…"
                            : "Queued"}
                    </span>
                  )}
                  <Tooltip label={`Remove ${f.split(/[\\/]/).pop() ?? f}`}>
                    <button
                      className="ui-btn-icon shrink-0 text-text-dim hover:text-danger"
                      onClick={() => removeFile(f)}
                      aria-label={`Remove ${basename(f)}`}
                    >
                      <X size={13} />
                    </button>
                  </Tooltip>
                </li>
                );
              })}
              {!showAllFiles && files.length > 500 && (
                <li>
                  <button
                    type="button"
                    className="w-full rounded px-2 py-1 text-left text-xs text-accent hover:bg-bg-elev-2"
                    onClick={() => setShowAllFiles(true)}
                  >
                    Show all {files.length} selected files
                  </button>
                </li>
              )}
            </ul>
          </div>
        )}
      </div>

      {/* Step 2: options (collapsed by default) */}
      <div className="ui-surface">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-medium">
            <Sparkles size={16} className="text-accent" />
            2 · Options
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-border bg-bg px-2.5 py-1 text-[11px] text-text-dim">
              Profile: {activeProfile || "default"}
            </span>
            {autoRouteEnabled(config as Record<string, unknown> | null) && (
              <Tooltip
                label="Documents, spreadsheets and audio are analysed with their own profiles automatically."
                side="bottom"
              >
                <span className="rounded-full border border-accent/30 bg-accent/10 px-2.5 py-1 text-[11px] font-semibold text-accent">
                  Auto-routed by type
                </span>
              </Tooltip>
            )}
            <button
              type="button"
              className="ui-btn ui-btn-secondary"
              aria-expanded={showOptions}
              onClick={() => setShowOptions((v) => !v)}
            >
              <Settings2 size={14} />
              {showOptions ? "Hide options" : "More options"}
            </button>
          </div>
        </div>

        {showOptions && (
        <div className="mt-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor="analysis-profile" className="mb-1 block text-xs font-medium text-text-dim">
              AI profile
            </label>
            <select
              id="analysis-profile"
              className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
              value={activeProfile}
              onChange={(e) => setProfile(e.target.value)}
            >
              {options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="analysis-language" className="mb-1 block text-xs font-medium text-text-dim">
              Language
            </label>
            <select
              id="analysis-language"
              className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
              value={analysisSettings.language}
              onChange={(e) => patch({ language: e.target.value })}
            >
              {LANGUAGES.map((l) => (
                <option key={l.value} value={l.value}>
                  {l.label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <button
          className="mt-3 flex items-center gap-1.5 text-xs text-accent hover:underline"
          onClick={() => setShowSettings((v) => !v)}
        >
          <Settings2 size={14} />
          {showSettings ? "Hide advanced settings" : "Show advanced settings"}
        </button>

        {showSettings && (
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="analysis-case-style" className="mb-1 block text-xs font-medium text-text-dim">
                Case style
              </label>
              <select
                id="analysis-case-style"
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                value={analysisSettings.case_style}
                onChange={(e) => patch({ case_style: e.target.value })}
              >
                {CASE_STYLES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="analysis-max-chars" className="mb-1 block text-xs font-medium text-text-dim">
                Max filename chars (0 = no limit)
              </label>
              <input
                id="analysis-max-chars"
                type="number"
                min={0}
                className="w-full rounded-md border border-border bg-bg px-3 py-2 text-sm"
                value={analysisSettings.max_chars}
                onChange={(e) =>
                  patch({ max_chars: Math.max(0, Number(e.target.value) || 0) })
                }
              />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={analysisSettings.sort_folders}
                onChange={(e) => patch({ sort_folders: e.target.checked })}
              />
              Sort into category folders
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={analysisSettings.skip_rename}
                onChange={(e) => patch({ skip_rename: e.target.checked })}
              />
              Skip rename (metadata only)
            </label>
            <label className="flex items-center gap-2 text-sm sm:col-span-2">
              <input
                type="checkbox"
                checked={analysisSettings.skip_metadata}
                onChange={(e) => patch({ skip_metadata: e.target.checked })}
              />
              Skip metadata writing
            </label>
          </div>
        )}
        </div>
        )}
      </div>

      {/* Run */}
      <div className="flex items-center gap-3">
        <button
          className="ui-btn ui-btn-primary"
          onClick={runAnalysis}
          disabled={progress.running || runBlockReason !== null}
        >
          <Play size={16} />
          {progress.running ? "Running…" : "Run AI Analysis"}
          {!progress.running && (
            <kbd className="ml-1 rounded border border-white/30 px-1 text-[10px] opacity-80">
              Ctrl+Enter
            </kbd>
          )}
        </button>
        {progress.running && (
          <button
            className="ui-btn ui-btn-danger"
            onClick={cancel}
            disabled={cancelRequested}
          >
            <Square size={16} />
            {cancelRequested ? "Stopping after this file finishes…" : "Cancel"}
          </button>
        )}
      </div>
      {!progress.running && !runBlockReason && (
        <p className="text-xs text-text-dim">
          {profileSummary ? (
            <>Profiles: {profileSummary}</>
          ) : (
            <>
              Profile: {options.find((o) => o.value === activeProfile)?.label ?? activeProfile} ·
              Auto-routing by type{" "}
              {autoRouteEnabled(config as Record<string, unknown> | null) ? "on" : "off"}
            </>
          )}
        </p>
      )}
      {runBlockReason && !progress.running && (
        <div className="flex flex-wrap items-center gap-2 text-sm text-warn" role="status">
          <span>{runBlockReason}</span>
          {aiBlocked && (
            <button
              type="button"
              className="ui-btn ui-btn-secondary"
              style={{ padding: "4px 10px" }}
              onClick={() => {
                void onOpenSetup();
              }}
            >
              Set up AI
            </button>
          )}
        </div>
      )}

      {/* Lost-connection probe banner (non-blocking) */}
      {lostCheck.phase === "checking" && (
        <div
          className="flex items-center gap-2 rounded-lg border border-warn/40 bg-warn/10 px-4 py-2.5 text-sm text-warn"
          role="status"
        >
          <Spinner size={15} />
          Connection lost - checking whether analysis finished on this computer…
        </div>
      )}
      {lostCheck.phase === "unconfirmed" && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-warn/40 bg-warn/10 px-4 py-2.5 text-sm text-warn">
          <span>
            Still running on this computer, but we can’t follow it here. Check Staging
            in a minute, or re-run.
          </span>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            style={{ padding: "4px 10px" }}
            onClick={() => {
              const runId = lostCheck.runId ?? runIdRef.current;
              setLostCheck({ phase: "checking", runId });
              void probeRun(runId);
            }}
          >
            Check again
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            style={{ padding: "4px 10px" }}
            onClick={runAnalysis}
          >
            Re-run
          </button>
        </div>
      )}

      {/* Progress */}
      {(progress.running || progress.log.length > 0) && (
        <div className="ui-surface">
          <div className="ui-steps" aria-label="Analysis progress">
            {ANALYSIS_STEPS.map((step, index) => {
              const current = stepIndexFor(progress.status);
              const state = index < current ? "done" : index === current ? "current" : "todo";
              const isFinal = index === ANALYSIS_STEPS.length - 1;
              const clickable = isFinal && progress.status === "complete";
              return (
                <div
                  key={step.label}
                  className={`ui-step ui-step-${state} ${
                    clickable ? "cursor-pointer hover:opacity-80" : ""
                  }`}
                  onClick={
                    clickable ? () => getStagingThenNavigate("/staging") : undefined
                  }
                >
                  <span className="ui-step-dot">
                    {state === "done" ? <Check size={12} /> : index + 1}
                  </span>
                  <span>{step.label}</span>
                </div>
              );
            })}
          </div>
          {Object.keys(results).length > 0 && (
            <div className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
              {(showAllResults
                ? Object.entries(results)
                : Object.entries(results).slice(0, 500)
              ).map(([path, result]) => (
                <div key={path} className="rounded-md border border-border bg-bg p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-[11px] text-text-dim" title={path}>
                      {result.originalName}
                    </span>
                    <span className="shrink-0 rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-semibold text-accent">
                      {result.category}
                    </span>
                  </div>
                  <p
                    className="mt-1 truncate text-sm font-medium text-text"
                    title={result.stagedName || undefined}
                  >
                    {result.stagedName || "Analyzing..."}
                  </p>
                  {result.tags.length > 0 && (
                    <p
                      className="mt-1 truncate text-[11px] text-text-dim"
                      title={result.tags.join(", ")}
                    >
                      {result.tags.join(", ")}
                    </p>
                  )}
                  {result.summary && (
                    <p className="mt-1 truncate text-[11px] text-text-dim" title={result.summary}>
                      {result.summary}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
          {!showAllResults && Object.keys(results).length > 500 && (
            <button
              type="button"
              className="mb-3 text-xs text-accent hover:underline"
              onClick={() => setShowAllResults(true)}
            >
              Show all {Object.keys(results).length} result cards
            </button>
          )}
          <div className="mb-2 flex items-center justify-between text-sm">
            <span className="font-medium">
              Progress — {progress.processed}/{progress.total}
            </span>
            <span className="flex items-center gap-2 rounded-full bg-bg px-2 py-0.5 text-xs text-text-dim">
              {progress.running && progress.processed === 0 && (
                <Spinner size={12} />
              )}
              {progress.status}
              {progress.running &&
                formatEta(
                  estimateRemainingMs(
                    progress.processed,
                    progress.total,
                    Date.now() - runStartedAtRef.current,
                  ),
                ) && (
                  <span>
                    ·{" "}
                    {formatEta(
                      estimateRemainingMs(
                        progress.processed,
                        progress.total,
                        Date.now() - runStartedAtRef.current,
                      ),
                    )}
                  </span>
                )}
            </span>
          </div>
          <div
            className="h-2 w-full overflow-hidden rounded-full bg-bg-elev-2"
            role="progressbar"
            aria-label="Analysis progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
          >
            <motion.div
              className="h-full w-full origin-left bg-accent"
              initial={{ scaleX: 0 }}
              animate={{ scaleX: pct / 100 }}
              transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
            />
          </div>
          <div
            ref={logRef}
            className="mt-3 h-44 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-bg p-2 font-mono text-xs leading-relaxed text-text-dim"
          >
            {progress.log.join("\n")}
          </div>
          {!progress.running && failedFiles.length > 0 && (
            <button
              type="button"
              className="ui-btn ui-btn-secondary mt-3"
              onClick={rerunFailed}
            >
              Re-run {failedFiles.length} failed file{failedFiles.length === 1 ? "" : "s"} only
            </button>
          )}
          {progress.status === "complete" && (
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-ok/30 bg-ok/10 px-3 py-2 text-xs">
              <span>
                <span className="font-semibold">{completedCount}</span> asset
                {completedCount === 1 ? "" : "s"} analysed and staged.
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  className="ui-btn ui-btn-secondary"
                  onClick={() => getStagingThenNavigate("/staging")}
                >
                  Review
                </button>
                <button
                  type="button"
                  className="ui-btn ui-btn-primary"
                  onClick={() => getStagingThenNavigate("/commit")}
                >
                  Commit
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
