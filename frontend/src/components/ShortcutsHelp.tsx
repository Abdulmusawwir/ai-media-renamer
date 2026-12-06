/**
 * Shared keyboard-shortcuts help panel (Staging toolbar + App sidebar).
 * Non-modal dialog content: Esc closes and the parent returns focus to its
 * opener button via onClose.
 */
export function ShortcutsHelpPanel({ onClose }: { onClose: () => void }) {
  return (
    <div
      role="dialog"
      aria-label="Keyboard shortcuts"
      className="rounded-lg border border-border bg-bg-elev p-4 text-sm shadow-xl"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="mb-2 flex items-center justify-between">
        <h3 className="font-medium">Keyboard shortcuts</h3>
        <button
          type="button"
          className="ui-btn ui-btn-secondary"
          style={{ padding: "4px 10px" }}
          autoFocus
          onClick={onClose}
        >
          Close
        </button>
      </div>
      <ul className="grid grid-cols-1 gap-1 text-text-dim sm:grid-cols-2">
        <li><kbd>↑</kbd>/<kbd>↓</kbd> Move between rows</li>
        <li><kbd>Shift</kbd>+<kbd>↑</kbd>/<kbd>↓</kbd> Select a range</li>
        <li><kbd>Space</kbd> Select focused row</li>
        <li><kbd>Page Up</kbd>/<kbd>Page Down</kbd> Move 10 rows</li>
        <li><kbd>Home</kbd>/<kbd>End</kbd> First/last visible row</li>
        <li><kbd>Enter</kbd> Edit proposed filename</li>
        <li><kbd>Esc</kbd> Back to the row</li>
        <li><kbd>Delete</kbd> Remove selected rows</li>
        <li><kbd>Ctrl</kbd>+<kbd>Z</kbd> Restore removed rows</li>
        <li><kbd>Ctrl</kbd>+<kbd>Enter</kbd> Run analysis (Analysis page)</li>
        <li><kbd>Ctrl</kbd>+<kbd>S</kbd> Save session (not staging edits - those autosave)</li>
      </ul>
    </div>
  );
}
