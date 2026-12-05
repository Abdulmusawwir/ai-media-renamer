# Handover — current repository state

Facts on disk, not conversation history. Read this before making changes.

## Current work

- `main` clean. Latest code change: `487b2b9` (setup window built off the main thread).
- Version stays **2.2.6**. The release assets were replaced again with the in-app setup build after installed testing exposed and fixed blank-window issues.
- Task complete: setup runs in a styled React/Tauri window, the Tk wizard and splash window are gone from the desktop path, cancelling setup no longer restarts the app, and the model download was verified end to end on the installed build.

## Completed

- Extracted `bootstrap.run_setup_flow` as the single setup engine; Tk (source/headless) and the API call the same steps.
- Added `/api/setup/plan|status|start|cancel` with progress events, validation and cooperative cancellation (`SetupCancelledError` re-raised by installers).
- React `/setup` page (select → plan → running) in a dedicated Tauri window created from config like the main window and built on a worker thread; tray setup and the missing-AI banner open the same window without stopping the backend.
- Confirmation plan derives dependencies and recommended models from the selected use cases; nothing is preselected.
- Removed the splash window and `src-tauri/splash`; `frontendDist` points at the SPA build and both capabilities include `setup`.
- Earlier in this release line: setup-before-server ordering fix, failure logging to `cache/debug.log`, Phase A/B guided Analysis, session restore by filename, per-file status by full path, and removal of the duplicate PyInstaller install.

## Verification performed

| Check | Command | Result |
|---|---|---|
| Python lint | `python -m ruff check .` | passed |
| Python tests | `python -m pytest -q` | 454 passed, 1 skipped |
| Version validator | `python scripts/check_versions.py --tag v2.2.6 --latest-json dist/latest.json` | all versions match |
| TypeScript | `npx tsc --noEmit -p tsconfig.json` | exit 0 |
| Frontend tests | `npm test` | 8 files, 41 tests passed |
| Frontend build | `npm run build` | passed |
| Rust format/lint/tests | `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test` (GNU tweaks) | clean / clean / 18 passed |
| PR checks | #21, #23, #24, #25, #26, #27 | all green, including required `tests` |
| Installer signature | minisign verification with configured public key | verified; local installer hash matches the published asset |
| Installed setup window | Playwright over CDP on the installed build | banner button opened `/setup`; shell log shows window created and navigation requested |
| Model download | Videos profile through the in-app setup window | Qwen 2 VL 7B (4,683,072,416 bytes) + mmproj (721,032,672 bytes) + Whisper downloaded and checksum-verified; setup success; `/api/environment` reports `llamacpp_running=true`, `model_available=true`, `vision_models=["qwen2.5vl:7b"]` |
| Installed analysis | Playwright on Analysis with `play_pause_buttons.mp4` | 1 asset analysed and staged, result card shown, 0 console errors |

No E2E suite exists; browser checks were manual Playwright runs. Two blank-window defects were found by installed testing and fixed before the final build: external windows need an explicit navigate after the webview is ready, and the window must be built off the main thread on Windows.

## Pending / uncommitted

- None. Working tree clean on `main` apart from this handover update.

## Waiting on the user

- Tray menu clicks for Show and Quit.
- Clean-machine first-run wizard with an empty `%APPDATA%\ai-media-renamer` and no network cache.
- Any future push, merge or release needs a new explicit yes. Version stays 2.2.6.

## Warnings and hard stops

- No database, SQL migrations, cron schedules or live database exist.
- CI needs `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`; local updater key is `C:\Users\AMQB\.tauri\ai-media-renamer.key`.
- `main` is protected by the **Protect main** ruleset: pull request required, `tests` check required.
- Session restore returns staged assets and an asset count only — not the AI profile or settings.
- Because the version stays 2.2.6, existing installs do not auto-update; users must reinstall manually.
- Setup failures are in `cache\debug.log` and `logs\llamacpp_server.log`; the in-app page shows streamed progress events.

## Git state to inspect first

`git status -sb` and `git log --oneline -15`. Expect `487b2b9` plus this handover commit on `main`.
