# superpowers/ — historical design records

Dated records of the v2.2.0 Tauri desktop work. Nothing in this
folder is live guidance; both documents were partly superseded by
the shipped v2.2.6 build.

| Document | Date | Status |
|---|---|---|
| [specs/2026-11-08-tauri-desktop-design.md](specs/2026-11-08-tauri-desktop-design.md) | 2026-11-08, approved 2026-11-10 | Implemented in v2.2.0; superseded in part (see banner at top of file) |
| [plans/2026-11-10-tauri-desktop.md](plans/2026-11-10-tauri-desktop.md) | 2026-11-10 | Historical execution plan; unchecked boxes are the original task order, not current work |

What changed after these were written (details in each file's top
banner):

- The splash window was removed; the main window is shown as soon as
  it is created.
- Desktop setup moved from the Tk wizard child process to the in-app
  `/setup` window (`/api/setup/*` + `bootstrap.run_setup_flow`).
  Tk remains for source/headless runs only.
- Backend startup failures show an in-app startup-error page instead
  of a native dialog.

For live architecture use [../HANDOVER.md](../HANDOVER.md) and
[../DECISIONS.md](../DECISIONS.md).

Reviewed 2026-12-06; bodies intentionally unchanged.
