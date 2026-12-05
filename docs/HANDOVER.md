# Handover — current repository state

Facts on disk, not conversation history. Read this before making changes.

## Current work

- Active branch: `feat/in-app-setup` (local; **not pushed**).
- Base: `main` at `4c85149`.
- Task: replace the standalone Tk setup wizard and splash window with the main app's React/Tauri UI, and make cancelling setup return to the app instead of restarting the shell.
- Version stays **2.2.6**. The published installer still contains the previous build; this branch is not shipped yet.

## Completed on this branch

- Extracted the setup steps into `bootstrap.run_setup_flow`; the Tk wizard and the new API call the same engine.
- Added `/api/setup/plan`, `/status`, `/start`, and `/cancel` routes with an in-memory progress reporter and cooperative cancellation.
- Added a React `/setup` page using the app shell and design tokens: use-case selection, download plan, progress and log events, cancel and back-to-app actions.
- Desktop opens setup in a dedicated styled Tauri window (`open_setup_window`) with the desktop token injected, instead of stopping the backend and spawning the Tk wizard.
- Tray "Setup & Dependencies" now opens that same window; cancelling no longer stops the backend or restarts the app.
- Removed the separate splash window and deleted `src-tauri/splash`; `frontendDist` now points at the real SPA build (`../frontend/dist`), and both capabilities include the `setup` window.
- Setup cancellation is a shared `bootstrap.SetupCancelledError`, re-raised by installers so mirror fallbacks do not swallow it.
- Fixed a React effect loop on the Setup page caused by depending on a callback rebuilt from `useToast()` on every render.

## Previously shipped on main (v2.2.6 asset replacement)

- First-run setup ordering fix and failure logging to `cache/debug.log`.
- Phase A/B guided Analysis, session restore by filename, per-file status by full path.
- Duplicate `pyinstaller` install removed from CI and the desktop build script.

## Verification performed

| Check | Command | Result |
|---|---|---|
| Python lint | `python -m ruff check .` | passed |
| Python tests | `python -m pytest -q` | 454 passed, 1 skipped |
| Version validator | `python scripts/check_versions.py --tag v2.2.6` | all versions match |
| TypeScript | `npx tsc --noEmit -p tsconfig.json` | exit 0 |
| Frontend tests | `npm test` | 8 files, 41 tests passed |
| Frontend build | `npm run build` | passed |
| Rust format | `cargo fmt --check` | exit 0 |
| Rust lint | `cargo clippy --all-targets -- -D warnings` | exit 0 |
| Rust tests | `cargo test` with GNU harness tweaks | 18 passed |
| Browser pass | Playwright against the backend-served build at `/setup` | heading, all use cases, Review plan and Start setup present; 0 console errors after the effect-loop fix |

No E2E suite exists; browser checks were manual Playwright runs. The dedicated Tauri setup window and its capability grant need an installed build to verify end to end. The full model download was not performed.

## Pending / uncommitted

- Working tree on `feat/in-app-setup` at the end of the build stage; commit locally after the verification gate.

## Waiting on the user

- Approval to push, merge and replace the v2.2.6 assets again with this build.
- Installed-build verification of the setup window (open, select, cancel, and complete).
- Tray menu clicks for Show and Quit.
- Clean-machine first-run wizard with an empty `%APPDATA%\ai-media-renamer`.

## Warnings and hard stops

- No database, SQL migrations, cron schedules or live database exist.
- CI needs `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`; local updater key is `C:\Users\AMQB\.tauri\ai-media-renamer.key`.
- `main` is protected by the **Protect main** ruleset: pull request required, `tests` check required.
- Session restore returns staged assets and an asset count only — not the AI profile or settings.
- Because the version stays 2.2.6, existing installs do not auto-update; users must reinstall manually.
- Setup failures are in `cache\debug.log` and `logs\llamacpp_server.log`; the in-app page shows the streamed progress events.

## Git state to inspect first

`git status -sb` and `git log --oneline -15`. Expect the in-app setup commits on top of `4c85149`.
