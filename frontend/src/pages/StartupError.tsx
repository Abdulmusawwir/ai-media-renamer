import { useEffect, useState } from "react";
import { AlertTriangle, FolderOpen, Power, RefreshCw } from "lucide-react";
import { desktop, isDesktop } from "../desktop";

// Shown in its own Tauri window when the backend cannot start, instead of a
// native dialog. The shell sets __AMR_STARTUP_ERROR__ via an initialization
// script and stores the message behind the startup_error command.
export default function StartupError() {
  const [message, setMessage] = useState("The backend could not start.");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!isDesktop) return;
    void desktop
      .invoke<string | null>("startup_error")
      .then((value) => {
        if (value) setMessage(value);
      })
      .catch(() => undefined);
  }, []);

  const act = async (cmd: string) => {
    setBusy(true);
    try {
      await desktop.invoke(cmd);
    } catch {
      /* the shell is already in a failed state; keep the page readable */
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg p-6 text-text">
      <div className="ui-surface w-full max-w-md space-y-4 text-center">
        <span className="ui-empty-icon mx-auto">
          <AlertTriangle size={22} />
        </span>
        <div>
          <h1 className="text-lg font-semibold">AI Media Renamer couldn’t start</h1>
          <p className="mt-1 text-sm text-text-dim">
            Its local backend did not come up. Details are in the logs.
          </p>
        </div>
        <p className="max-h-32 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-bg p-3 text-left font-mono text-xs leading-relaxed text-text-dim">
          {message}
        </p>
        <div className="flex flex-wrap justify-center gap-2">
          <button
            type="button"
            className="ui-btn ui-btn-primary"
            disabled={busy}
            onClick={() => void act("retry_startup")}
          >
            <RefreshCw size={14} /> Retry
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            disabled={busy}
            onClick={() => void act("open_logs")}
          >
            <FolderOpen size={14} /> Open Logs
          </button>
          <button
            type="button"
            className="ui-btn ui-btn-secondary"
            disabled={busy}
            onClick={() => void act("quit_app")}
          >
            <Power size={14} /> Quit
          </button>
        </div>
      </div>
    </div>
  );
}
