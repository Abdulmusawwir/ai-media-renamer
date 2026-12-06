import { AnimatePresence, motion } from "framer-motion";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
import { useStore } from "../store";
import { Tooltip } from "./Tooltip";

const ICONS = {
  success: CheckCircle2,
  error: AlertCircle,
  info: Info,
} as const;

const COLORS = {
  success: "text-ok border-ok/40 bg-ok/10",
  error: "text-danger border-danger/40 bg-danger/10",
  info: "text-accent border-accent/40 bg-accent/10",
} as const;

export default function Toaster() {
  const toasts = useStore((s) => s.toasts);
  const dismiss = useStore((s) => s.dismissToast);

  // Z-ladder (DESIGN.md rule 8): tooltip (50) < staging hover preview (60) < toaster (70).
  return (
    <div className="fixed top-4 right-4 z-[70] flex flex-col gap-2 w-80 max-w-[90vw]">
      <AnimatePresence initial={false}>
        {toasts.map((t) => {
          const Icon = ICONS[t.kind];
          return (
            <motion.div
              key={t.id}
              aria-live={t.kind === "error" ? "assertive" : "polite"}
              aria-atomic="true"
              layout
              initial={{ opacity: 0, x: 40, scale: 0.96 }}
              animate={{ opacity: 1, x: 0, scale: 1 }}
              exit={{
                opacity: 0,
                x: 40,
                scale: 0.96,
                // Exit faster than enter, back out the same edge (DESIGN.md rule 5).
                transition: { duration: 0.14, ease: [0.23, 1, 0.32, 1] },
              }}
              transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
              className={`flex items-start gap-2 rounded-lg border px-3 py-2.5 text-sm shadow-lg backdrop-blur ${COLORS[t.kind]}`}
            >
              <Icon size={16} className="mt-0.5 shrink-0" />
              <span className="flex-1 break-words">{t.message}</span>
              <Tooltip label="Dismiss notification">
                <button
                  onClick={() => dismiss(t.id)}
                  className="ui-btn-icon shrink-0 opacity-70 hover:opacity-100"
                  aria-label={`Dismiss notification: ${t.message}`}
                >
                  <X size={14} />
                </button>
              </Tooltip>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
