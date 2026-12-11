import { useEffect, useId, useRef, type ReactNode } from "react";

/**
 * Shared dialog on the native <dialog> element: free focus trap,
 * Esc/backdrop cancel, inert background. Cancel holds initial focus
 * (safe default for destructive actions). Parent owns `open` state and
 * closes it from the confirm/cancel handlers.
 *
 * Optional slots keep richer dialogs on the same focus/close logic:
 * `children` renders a body between the description and the buttons,
 * `busy`/`confirmDisabled` gate the confirm button, and `wide` widens the
 * panel for preview-style content.
 */
export default function ConfirmDialog({
  open,
  title,
  description,
  children,
  confirmLabel,
  danger = false,
  busy = false,
  confirmDisabled = false,
  wide = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  busy?: boolean;
  confirmDisabled?: boolean;
  wide?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      cancelRef.current?.focus();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className={`rounded-lg border border-border bg-bg-elev p-5 text-text shadow-xl ${
        wide ? "w-[min(560px,92vw)]" : "w-[min(440px,92vw)]"
      }`}
      onCancel={onCancel}
      onClick={(e) => {
        if (e.target === dialogRef.current) onCancel();
      }}
    >
      <h3 id={titleId} className="mb-2 text-base font-semibold">
        {title}
      </h3>
      {description && <div className="mb-4 text-sm text-text-dim">{description}</div>}
      {children}
      <div className="flex justify-end gap-2">
        <button
          ref={cancelRef}
          type="button"
          className="ui-btn ui-btn-secondary"
          onClick={onCancel}
        >
          Cancel
        </button>
        <button
          type="button"
          className={danger ? "ui-btn ui-btn-danger" : "ui-btn ui-btn-primary"}
          onClick={onConfirm}
          disabled={busy || confirmDisabled}
          aria-busy={busy || undefined}
        >
          {busy ? "Working…" : confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
