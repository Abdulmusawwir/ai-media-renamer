import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { Suspense, lazy, useEffect, useRef, useState, type ComponentType } from "react";
import { motion } from "framer-motion";
import {
  Film,
  Layers,
  Upload,
  History,
  Settings as SettingsIcon,
  Boxes,
  Cpu,
  PanelLeftClose,
  PanelLeftOpen,
  Keyboard,
} from "lucide-react";
import { ShortcutsHelpPanel } from "./components/ShortcutsHelp";
import { useEnvironment, useConfig, useSaveSession } from "./hooks/api";
import { useStore, useToast } from "./store";
import ErrorBoundary from "./components/ErrorBoundary";
import { Tooltip } from "./components/Tooltip";
import DesktopBridge from "./components/DesktopBridge";
import { getHealth } from "./api/client";
import { desktop, isDesktop } from "./desktop";
import Analysis from "./pages/Analysis";

const StagingPage = lazy(() => import("./pages/Staging"));
const CommitPage = lazy(() => import("./pages/Commit"));
const SessionsPage = lazy(() => import("./pages/Sessions"));
const SettingsPage = lazy(() => import("./pages/Settings"));
const ModelsPage = lazy(() => import("./pages/Models"));

// Pages stay mounted once visited (hidden with display:none) so switching
// away and back preserves component state and scroll position instead of
// remounting and flashing loading skeletons.
const PAGE_COMPONENTS: Record<string, ComponentType> = {
  analysis: Analysis,
  staging: StagingPage,
  commit: CommitPage,
  sessions: SessionsPage,
  settings: SettingsPage,
  models: ModelsPage,
};

const RouteSkeleton = () => (
  <div className="space-y-4" role="status" aria-label="Loading page">
    <div className="h-12 animate-pulse rounded-lg bg-bg-elev-2" />
    <div className="h-40 animate-pulse rounded-lg bg-bg-elev-2" />
    <div className="h-24 animate-pulse rounded-lg bg-bg-elev-2" />
  </div>
);

const NAV_ITEMS = [
  { to: "/analysis", label: "Analysis", icon: Upload, hint: "Add media and run AI analysis" },
  { to: "/staging", label: "Staging", icon: Layers, hint: "Review and edit AI suggestions" },
  { to: "/commit", label: "Commit & Export", icon: Film, hint: "Write changes to disk or export" },
  { to: "/sessions", label: "Sessions", icon: History, hint: "Open or delete saved sessions" },
  { to: "/settings", label: "Settings", icon: SettingsIcon, hint: "Configure the engine and updates" },
  { to: "/models", label: "Models", icon: Boxes, hint: "Download or inspect local models" },
];

// Warm each lazy page chunk on hover/focus so the first sidebar click does
// not flash the route fallback while the chunk loads.
const routePreloaders: Record<string, () => void> = {
  "/staging": () => { void import("./pages/Staging"); },
  "/commit": () => { void import("./pages/Commit"); },
  "/sessions": () => { void import("./pages/Sessions"); },
  "/settings": () => { void import("./pages/Settings"); },
  "/models": () => { void import("./pages/Models"); },
};

export default function App() {
  const navigate = useNavigate();
  const setEnvironment = useStore((s) => s.setEnvironment);
  const setConfig = useStore((s) => s.setConfig);
  const environment = useStore((s) => s.environment);
  const config = useStore((s) => s.config);

  const envQuery = useEnvironment();
  const configQuery = useConfig();
  const saveSessionMutation = useSaveSession();
  const toast = useToast();

  const [healthVersion, setHealthVersion] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    getHealth()
      .then((h) => {
        if (!cancelled && h?.version) setHealthVersion(String(h.version));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (envQuery.data) setEnvironment(envQuery.data);
  }, [envQuery.data, setEnvironment]);

  useEffect(() => {
    if (configQuery.data) setConfig(configQuery.data);
  }, [configQuery.data, setConfig]);

  const envOk = environment
    ? environment.ffmpeg && environment.exiftool
    : false;

  // The AI server starts behind the scenes, so the first answer can say it is
  // not ready yet. Ask again briefly instead of showing a stale warning.
  const readinessChecks = useRef(0);
  useEffect(() => {
    if (!isDesktop || environment?.llamacpp_running || readinessChecks.current >= 10) {
      return;
    }
    const refetch = envQuery.refetch;
    const timer = window.setInterval(() => {
      readinessChecks.current += 1;
      void refetch();
      if (readinessChecks.current >= 10) window.clearInterval(timer);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [isDesktop, environment?.llamacpp_running, envQuery.refetch]);

  // Refresh AI readiness when the window regains focus (e.g. after the
  // separate setup window closes) so the banner/status do not go stale.
  useEffect(() => {
    const refetch = envQuery.refetch;
    const onFocus = () => { void refetch(); };
    const onVisibility = () => {
      if (document.visibilityState === "visible") void refetch();
    };
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [envQuery.refetch]);

  // Keep "backend reachable" separate from "AI ready": /health only proves
  // FastAPI is alive, while /api/environment also knows about llama.cpp.
  const engineStatus = !environment
    ? { ok: false, label: "Backend not reachable", title: "No response from /api/environment" }
    : !envOk
    ? { ok: false, label: "Missing ffmpeg/exiftool", title: "Required media tools are missing" }
    : !environment.llamacpp_running
    ? { ok: false, label: "AI server not ready", title: "llama-server is not answering on the configured port" }
    : !environment.model_available
    ? { ok: false, label: "No AI model", title: "No vision GGUF is configured or available" }
    : { ok: true, label: "Engine + AI ready", title: "Tools, llama.cpp and the model are all available" };

  const aiNotReady = Boolean(environment)
    && (!environment?.llamacpp_running || !environment?.model_available);
  const [setupBusy, setSetupBusy] = useState(false);
  const onSetUpAi = async () => {
    if (!isDesktop) {
      navigate("/setup");
      return;
    }
    setSetupBusy(true);
    try {
      await desktop.runSetup();
      toast.info("Setup started. Follow the setup window.");
    } catch (err) {
      toast.error(`Could not start setup: ${String(err)}`);
    } finally {
      setSetupBusy(false);
    }
  };

  // Sidebar collapses to an icon rail below 1100px so the 960px window
  // minimum stays usable. A manual toggle overrides the auto state for
  // this session only.
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  // Silent one-shot update check shortly after launch (desktop only).
  // Failures stay silent - Settings remains the place for detailed errors.
  useEffect(() => {
    if (!isDesktop) return;
    const timer = window.setTimeout(() => {
      desktop
        .checkForUpdate()
        .then((u) => {
          if (u) {
            toast.info(`Update ${u.version} is available - open Settings to install it.`);
          }
        })
        .catch(() => undefined);
    }, 4000);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const shortcutsButtonRef = useRef<HTMLButtonElement>(null);
  const sidebarManual = useRef(false);
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1100px)");
    const update = () => {
      if (!sidebarManual.current) setSidebarCollapsed(!mq.matches);
    };
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);
  const toggleSidebar = () => {
    sidebarManual.current = true;
    setSidebarCollapsed((prev) => !prev);
  };

  const location = useLocation();
  const segment = location.pathname.split("/")[1] || "analysis";
  const [visited, setVisited] = useState<string[]>(() =>
    PAGE_COMPONENTS[segment] ? [segment] : ["analysis"]
  );
  const mainRef = useRef<HTMLElement | null>(null);
  const scrollBySegment = useRef<Record<string, number>>({});

  const prevSegmentRef = useRef<string | null>(null);
  useEffect(() => {
    if (!PAGE_COMPONENTS[segment]) return;
    setVisited((prev) =>
      prev.includes(segment) ? prev : [...prev, segment]
    );
    const prevSegment = prevSegmentRef.current;
    prevSegmentRef.current = segment;
    const timers: number[] = [];
    const tryFocusHeading = (): boolean => {
      if (prevSegment === null || prevSegment === segment || !mainRef.current) return true;
      // Never steal focus the user has already moved (e.g. into a dialog
      // opened within the retry window): only focus when focus is still on
      // the nav link that was clicked or on <body>.
      const active = document.activeElement;
      if (active && active !== document.body && active.tagName !== "A") return true;
      const headings = mainRef.current.querySelectorAll<HTMLElement>('h2[tabindex="-1"]');
      const visible = Array.from(headings).find((el) => el.getClientRects().length > 0);
      if (!visible) return false;
      visible.focus({ preventScroll: true });
      return true;
    };
    const raf = requestAnimationFrame(() => {
      if (mainRef.current) {
        mainRef.current.scrollTop = scrollBySegment.current[segment] ?? 0;
      }
      // On user-initiated navigation (not first mount), move focus to the
      // new page heading so keyboard users don't restart from the sidebar.
      // Lazy chunks mount after this frame, so retry briefly until it does.
      if (!tryFocusHeading()) {
        for (const delay of [50, 150, 300, 600]) {
          timers.push(window.setTimeout(tryFocusHeading, delay));
        }
      }
    });
    return () => {
      cancelAnimationFrame(raf);
      timers.forEach((t) => window.clearTimeout(t));
    };
  }, [segment]);

  // Global keyboard shortcuts. Modals/dialogs close on Escape; Delete removes
  // staged rows; Ctrl/Cmd+Enter runs analysis; Ctrl/Cmd+S saves; Ctrl/Cmd+Z
  // restores deleted staging rows (native text undo wins while typing).
  useEffect(() => {
    const isEditable = (el: EventTarget | null) => {
      const node = el as HTMLElement | null;
      if (!node) return false;
      const tag = node.tagName;
      return (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        node.isContentEditable
      );
    };

    const onKey = (e: KeyboardEvent) => {
      const meta = e.metaKey || e.ctrlKey;
      const path = location.pathname;
      const editable = isEditable(e.target);

      if (e.key === "Escape") {
        if (editable) {
          // Inside the staging grid the row handler (React, fires first)
          // already returned focus to the row - do not blur it to <body>.
          const target = e.target as HTMLElement;
          if (target.closest?.("tr[data-visible-index]")) return;
          target.blur();
          return;
        }
        window.dispatchEvent(new CustomEvent("amr:escape"));
        return;
      }

      if (e.key === "Delete") {
        if (editable) return;
        if (path.startsWith("/staging")) {
          e.preventDefault();
          window.dispatchEvent(new CustomEvent("amr:delete-selected"));
        }
        return;
      }

      if (meta) {
        if (e.key === "Enter") {
          if (path === "/analysis") {
            e.preventDefault();
            window.dispatchEvent(new CustomEvent("amr:run-analysis"));
            toast.info("Running analysis…");
          }
          return;
        }
        if (e.key.toLowerCase() === "s") {
          e.preventDefault();
          const { analysisSettings } = useStore.getState();
          let savedProfile = "";
          try {
            savedProfile = localStorage.getItem("amr:analysis-profile") ?? "";
          } catch {
            /* storage unavailable */
          }
          saveSessionMutation
            .mutateAsync({
              ...analysisSettings,
              ...(savedProfile ? { profile: savedProfile } : {}),
            })
            .then(() => toast.success("Session saved."))
            .catch((err) => toast.error(String(err)));
          return;
        }
        if (e.key.toLowerCase() === "z") {
          if (editable) return; // let native text undo work in fields
          if (path.startsWith("/staging")) {
            e.preventDefault();
            window.dispatchEvent(new CustomEvent("amr:undo-delete"));
          }
          return;
        }
      }
    };

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [location.pathname, saveSessionMutation, toast]);

  return (
    <>
      <DesktopBridge />
      <div className="app-shell flex min-h-screen text-text">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-[80] focus:rounded-md focus:bg-accent focus:px-3 focus:py-2 focus:text-white"
      >
        Skip to main content
      </a>
      {/* Width animation is a documented exception to DESIGN.md rule 4:
          the sidebar has no transform equivalent (labels reflow). */}
      <aside
        className={`flex shrink-0 flex-col border-r border-border bg-bg-elev p-3 transition-[width] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] ${
          sidebarCollapsed ? "w-16" : "w-56"
        }`}
      >
        <div
          className={`mb-5 flex items-center gap-2 px-2 py-1 ${
            sidebarCollapsed ? "justify-center px-0" : ""
          }`}
        >
          <span className="rounded-md bg-accent-2 px-2 py-1 text-xs font-bold text-white">
            AMR
          </span>
          {!sidebarCollapsed && (
            <span className="text-[13px] font-semibold">AI Media Renamer</span>
          )}
        </div>
        {!sidebarCollapsed && (
          <div className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-wider text-text-dim/70">
            Workspace
          </div>
        )}
        <nav className="flex flex-col gap-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <Tooltip key={item.to} label={item.hint} side="bottom">
                <NavLink
                  to={item.to}
                  onMouseEnter={() => routePreloaders[item.to]?.()}
                  onFocus={() => routePreloaders[item.to]?.()}
                  className={({ isActive }) =>
                    `ui-nav-link ${isActive ? "ui-nav-active" : ""} ${
                      sidebarCollapsed ? "justify-center" : ""
                    }`
                  }
                >
                  <Icon size={16} />
                  <span className={sidebarCollapsed ? "sr-only" : undefined}>
                    {item.label}
                  </span>
                </NavLink>
              </Tooltip>
            );
          })}
        </nav>
        <div className={`mt-3 flex flex-col gap-1 ${sidebarCollapsed ? "items-center" : "px-2"}`}>
          <Tooltip label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}>
            <button
              type="button"
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!sidebarCollapsed}
              onClick={toggleSidebar}
              className="ui-btn-icon flex items-center gap-2 text-text-dim"
            >
              {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
              {!sidebarCollapsed && <span className="text-xs">Collapse</span>}
            </button>
          </Tooltip>
          <Tooltip label="Keyboard shortcuts">
            <button
              ref={shortcutsButtonRef}
              type="button"
              aria-label="Keyboard shortcuts"
              aria-haspopup="dialog"
              aria-expanded={showShortcuts}
              onClick={() => setShowShortcuts((v) => !v)}
              className="ui-btn-icon flex items-center gap-2 text-text-dim"
            >
              <Keyboard size={16} />
              {!sidebarCollapsed && <span className="text-xs">Shortcuts</span>}
            </button>
          </Tooltip>
        </div>
        {!sidebarCollapsed && (
          <div className="mt-auto flex items-center gap-2 px-2 pt-3 text-[11px] text-text-dim">
            <span
              className={`h-2 w-2 rounded-full ${engineStatus.ok ? "bg-ok" : "bg-warn"}`}
              title={engineStatus.title}
            />
            {engineStatus.label}
          </div>
        )}
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-border bg-bg-elev px-5">
          <div className="flex items-center gap-2 text-sm">
            <span className="text-text-dim">Workspace</span>
            <span className="text-text-dim/60">/</span>
            <span className="font-medium">
              {NAV_ITEMS.find((item) => item.to === location.pathname)?.label ?? "AI Media Renamer"}
            </span>
          </div>
          <div className="flex items-center gap-3">
            <Tooltip label={engineStatus.title} side="left">
              <button type="button" className="ui-status-pill">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${engineStatus.ok ? "bg-ok" : "bg-warn"}`}
                  aria-hidden="true"
                />
                {engineStatus.label}
              </button>
            </Tooltip>
            {Boolean(healthVersion || (config && config.version)) && (
              <div className="flex items-center gap-2 text-xs text-text-dim">
                <Cpu size={14} />
                v{healthVersion ?? String(config?.version)}
              </div>
            )}
          </div>
        </header>

        {aiNotReady && (
          <div className="flex flex-wrap items-center gap-3 border-b border-warn/40 bg-warn/10 px-5 py-3 text-sm">
            <Cpu size={18} className="shrink-0 text-warn" />
            <div className="min-w-0 flex-1">
              <div className="font-semibold text-text">AI isn't set up yet</div>
              <div className="text-xs text-text-dim">
                Analysis needs a local AI model. It downloads once and stays on this
                machine; this page updates when it’s ready.
              </div>
            </div>
            <button
              type="button"
              className="ui-btn ui-btn-primary"
              onClick={onSetUpAi}
              disabled={setupBusy}
            >
              {setupBusy ? "Starting setup…" : "Set up AI now"}
            </button>
          </div>
        )}

        <main
          id="main"
          tabIndex={-1}
          ref={mainRef}
          className="flex-1 overflow-auto p-5"
          onScroll={(event) => {
            scrollBySegment.current[segment] = event.currentTarget.scrollTop;
          }}
        >
          <motion.div
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
            className="mx-auto w-full max-w-[1400px]"
          >
            {/* Keep-alive: visited pages stay mounted (hidden) so switching
                back preserves state and scroll instead of remounting. Each
                page keeps its own error boundary so a crash on one route
                does not tear down the app shell. */}
            {visited.map((key) => {
              const Page = PAGE_COMPONENTS[key];
              const active = key === segment;
              return (
                <div key={key} hidden={!active}>
                  <ErrorBoundary label="this page">
                    <Suspense fallback={active ? <RouteSkeleton /> : null}>
                      <Page />
                    </Suspense>
                  </ErrorBoundary>
                </div>
              );
            })}
          </motion.div>
        </main>
      </div>
      {showShortcuts && (
        <div className="fixed bottom-4 left-4 z-[70] w-96 max-w-[92vw]">
          <ShortcutsHelpPanel
            onClose={() => {
              setShowShortcuts(false);
              shortcutsButtonRef.current?.focus();
            }}
          />
        </div>
      )}
    </div>
    </>
  );
}
