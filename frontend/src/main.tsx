import React, { lazy, Suspense } from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import App from "./App";
import { queryClient } from "./lib/query";
import Toaster from "./components/Toaster";
import ErrorBoundary from "./components/ErrorBoundary";
import Analysis from "./pages/Analysis";
import StartupError from "./pages/StartupError";
import { getAnalysisToken, setAuthReady, setDesktopToken } from "./api/client";
import { isDesktop } from "./desktop";

// Analysis is the landing page, so it stays in the initial bundle. The heavier
// table/settings pages (and their chart dependencies) load on demand.
const Staging = lazy(() => import("./pages/Staging"));
const Commit = lazy(() => import("./pages/Commit"));
const Sessions = lazy(() => import("./pages/Sessions"));
const Settings = lazy(() => import("./pages/Settings"));
const Models = lazy(() => import("./pages/Models"));
const Setup = lazy(() => import("./pages/Setup"));

const RouteFallback = () => (
  <div className="space-y-4" role="status" aria-label="Loading page">
    <div className="h-12 animate-pulse rounded-lg bg-bg-elev-2" />
    <div className="h-40 animate-pulse rounded-lg bg-bg-elev-2" />
    <div className="h-24 animate-pulse rounded-lg bg-bg-elev-2" />
  </div>
);

// Warm the lazy route chunks after first paint so sidebar switches are
// instant instead of showing the fallback on first visit.
const preloadRoutes = () => {
  void import("./pages/Staging");
  void import("./pages/Commit");
  void import("./pages/Sessions");
  void import("./pages/Settings");
  void import("./pages/Models");
  void import("./pages/Setup");
};
const idleCallback = (
  window as Window & {
    requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number;
  }
).requestIdleCallback;
if (idleCallback) {
  idleCallback.call(window, preloadRoutes, { timeout: 2000 });
} else {
  window.setTimeout(preloadRoutes, 1200);
}

// Best-effort: fetch a LAN auth token up front so REST calls (staging, commit,
// rollback) carry the bearer header when the backend has auth enabled. Failures
// are non-fatal (default mode is auth-disabled).
if (isDesktop) {
  const w = window as unknown as { __AMR_DESKTOP_TOKEN__?: string };
  setDesktopToken(w.__AMR_DESKTOP_TOKEN__ ?? null);
} else {
  setAuthReady(getAnalysisToken());
}

const startupErrorMode = Boolean(
  (window as unknown as { __AMR_STARTUP_ERROR__?: boolean }).__AMR_STARTUP_ERROR__
);

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <ErrorBoundary label="the app">
      <QueryClientProvider client={queryClient}>
        {/* JS-driven motion must honour the OS reduced-motion setting too;
            the CSS kill-switch in styles.css only covers stylesheets
            (DESIGN.md rule 7). */}
        <MotionConfig reducedMotion="user">
        {startupErrorMode ? (
          <StartupError />
        ) : (
        <BrowserRouter>
          <Suspense fallback={<RouteFallback />}>
            <Routes>
              {/* Setup is intentionally outside the app shell: a focused,
                  minimal window with no sidebar, header or banners. */}
              <Route path="/setup" element={<Setup />} />
              <Route path="/" element={<App />}>
                <Route index element={<Navigate to="/analysis" replace />} />
                <Route path="analysis" element={<Analysis />} />
                <Route path="staging" element={<Staging />} />
                <Route path="commit" element={<Commit />} />
                <Route path="sessions" element={<Sessions />} />
                <Route path="settings" element={<Settings />} />
                <Route path="models" element={<Models />} />
                <Route path="*" element={<Navigate to="/analysis" replace />} />
              </Route>
            </Routes>
          </Suspense>
        </BrowserRouter>
        )}
        <Toaster />
        </MotionConfig>
      </QueryClientProvider>
    </ErrorBoundary>
  </React.StrictMode>
);
