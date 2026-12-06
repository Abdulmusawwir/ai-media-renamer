import { useEffect, useId, useRef, type ReactNode } from "react";

/**
 * Shared confirmation dialog on the native <dialog> element: free focus
 * trap, Esc/backdrop cancel, inert background. Cancel holds initial focus
 * (safe default for destructive actions). Parent owns `open` state and
 * closes it from the confirm/cancel handlers.
 */
export default function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  danger = false,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  description?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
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
      className="w-[min(440px,92vw)] rounded-lg border border-border bg-bg-elev p-5 text-text shadow-xl"
      onCancel={onCancel}
      onClick={(e) => {
        if (e.target === dialogRef.current) onCancel();
      }}
    >
      <h3 id={titleId} className="mb-2 text-base font-semibold">
        {title}
      </h3>
      {description && <div className="mb-4 text-sm text-text-dim">{description}</div>}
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
        >
          {confirmLabel}
        </button>
      </div>
    </dialog>
  );
}
