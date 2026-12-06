# Handover — current repository state

Facts on disk, not conversation history. Read this before making changes.

## Current work

- `main` is the v2.2.6 release line. The 2026-12-06 ship run (CI documentation checker, `.doc` removal, UI accessibility essentials, collapsible sidebar) is merged to `main` via PR #45; the pipeline branch was deleted after merge. The same-day **Emil skills pilot** (PR #47: vendored pinned agent skills + root `DESIGN.md`, motion subtraction/reduced-motion coverage, duplicate-basename staging identity, capped/searchable folder browsing) merges to `main` with this documentation pass. Start navigation at `docs/README.md`.
- Version stays **2.2.6**. The release assets were replaced with the ship-run build after installed verification; the pilot is **not** yet in the published assets (next release/replacement decision pending — see Warnings).
- Task complete: minimal setup window, visible launch, instant sidebar navigation, keep-alive pages, resumable downloads, custom setup title bar, an in-app startup-error page, the CI documentation checker, `.doc` removal, UI accessibility essentials, the collapsible sidebar, and the Emil skills pilot. Tray Show/Quit confirmed working by the user.

## Completed

- Emil skills pilot (PR #47): three upstream motion skills (`review-animations`, `remove-animations`, `improve-animations` from emilkowalski/skills, MIT) vendored pinned at commit `f2a50de016` under `.opencode/skills/` with `PROVENANCE.md`; root `DESIGN.md` holds the local UI rules (ranked below `prd.md`/`AGENTS.md`, pointer in `AGENTS.md` for UI work). No new app dependencies, no library swaps.
- Motion subtraction + correctness: page stagger and table-row/panel fade-ins deleted, entrances 200ms on the shared `--ease-out` token, progress bars animate `scaleX` (not `width`), the Analysis settings `height` animation deleted, the Staging hover thumbnail positioned via ref instead of per-mousemove state, button press feedback, tooltip skip-delay grace, `<MotionConfig reducedMotion="user">` so JS motion honours reduced-motion (CSS kill-switch unchanged and deliberately not weakened), toasts capped at 5 with oldest-non-error eviction, success/info auto-dismiss (errors persist), and an explicit z-ladder (tooltip 50 < hover preview 60 < toaster 70).
- Staging identity data-safety fix: selection/delete/bulk key on `original_path`, falling back to a server-assigned `asset_id` for path-less rows, then filename — same-named files in different folders can no longer be edited/deleted together. CSV export/import carries an optional trailing `original_path` column; legacy 5-column CSVs import unchanged and the import route stamps each row a unique `asset_id`. Bare-name bulk matching remains server-side for older clients only.
- Huge-folder usability: `/api/browse` gained optional `limit`/`q` plus additive `total_folders`/`total_files`/`truncated` (no-limit callers get the identical full listing); the picker requests a 2,000-per-list first page, shows real totals when truncated, and debounces its filter into server-side search. Rendered lists (picker, Analysis selected files/results) cap at 500 DOM rows with "show all/expand" controls; long names middle-truncate (`middleTruncate()`, code-point-safe) with the full text on `title`.
- Sidebar collapses to an icon rail below 1100px (manual toggle overrides for the session only, not persisted); the old 1024px narrow-width banner is gone and the 960px Tauri minimum width is supported.
- Accessibility essentials: filled primary/danger buttons use strong colour tokens (`--accent-2`/`--accent-strong`, `--danger-strong`) so white button text passes AA contrast while base `--accent`/`--danger` remain for text on dark; toasts announce through a polite live region; Setup/Analysis progress tracks carry progressbar semantics; folder-picker file rows are real buttons (disabled when not media); Ctrl+Z never hijacks typing in editable fields and restores the last deleted staging batch (single-level undo with captured indexes).
- CI documentation checker (`scripts/check_doc_links.py`, Tests workflow step): hard-fails on broken relative links/anchors in tracked docs, undocumented `cli.py` flags, and undocumented `config.json` keys.
- `.doc` removed from `config.json` and all engine fallback extension lists: legacy Word files now skip as unsupported instead of failing mid-analysis (there is no `.doc` text extractor; `.docx` is unaffected). Recorded as resolved in `audit.md`.
- Pages are keep-alive: visited pages stay mounted (hidden) with per-page scroll restoration, so switching back preserves state instead of remounting.
- AI readiness refetches on window focus/visibility, so the banner clears after setup finishes in the other window without a reload.
- Downloads resume: the `.part` file survives transport failures and continues with a Range request; only checksum failures discard it.
- Setup window is frameless with an in-app title bar (minimize/maximize/close, drag region).
- Backend startup failures now show an in-app error page (Retry / Open Logs / Quit) instead of a native dialog.
- Sidebar items preload their lazy page chunk on hover/focus, so even a click before the idle preload runs does not flash the route fallback.
- The desktop build script copies the installer to `dist\AI-Media-Renamer-<version>-setup.exe` so it is not hidden in the bundle folder; the plain `ai-media-renamer.exe` in `target\release` is the app binary, not the installer (the bundle-folder NSIS file is the installer).
- Moved `/setup` outside the app shell: standalone minimal layout with no sidebar, header, banners or toasts from the main window.
- Main window is shown immediately on creation (backend is already ready), instead of waiting hidden in the tray for the SPA's `desktop_ready`.
- Lazy route chunks preload on idle and the route fallback is a skeleton, so sidebar switches measured 52–113 ms in the browser pass with no plain "Loading…" flash.
- Setup progress events are throttled (label changes always; progress/info at most 1/s), so the running log no longer repeats the same download line per chunk.
- Extracted `bootstrap.run_setup_flow` as the single setup engine; Tk (source/headless) and the API call the same steps.
- Added `/api/setup/plan|status|start|cancel` with progress events, validation and cooperative cancellation (`SetupCancelledError` re-raised by installers).
- React `/setup` page (select → plan → running) in a dedicated Tauri window created from config like the main window and built on a worker thread; tray setup and the missing-AI banner open the same window without stopping the backend.
- Confirmation plan derives dependencies and recommended models from the selected use cases; nothing is preselected.
- Removed the splash window and `src-tauri/splash`; `frontendDist` points at the SPA build and both capabilities include `setup`.
- Documentation brought to the shipped state: `docs/README.md` now indexes live vs historical docs, and the files under `docs/superpowers/` carry "current implementation" banners (splash removed, in-app `/setup`, visible-on-launch main window, startup-error page) instead of being rewritten. Their bodies remain the v2.2.0 audit trail.
- Documentation-vs-code audit (2026-12-06): living docs verified against the code (versions, routes, window behaviour, categories/profiles, installer paths) and three factual errors corrected — React version in `prd.md` (18, not 19), the installer bundles the backend/SPA only (llama.cpp is downloaded by setup), and the Node.js requirement in `README_TECH.md` (20+ works; CI tests use 24). At that time no code had changed since the keep-alive suite (superseded by the ship-run changes above).
- Earlier in this release line: setup-before-server ordering fix, failure logging to `cache/debug.log`, Phase A/B guided Analysis, session restore by filename, per-file status by full path, and removal of the duplicate PyInstaller install.

## Verification performed

| Check | Command | Result |
|---|---|---|
| Python lint | `python -m ruff check .` | passed |
| Python tests | `python -m pytest -q` | 467 passed, 1 skipped |
| Version validator | `python scripts/check_versions.py --tag v2.2.6 --latest-json dist/latest.json` | all versions match |
| TypeScript | `npx tsc --noEmit -p tsconfig.json` | exit 0 |
| Frontend tests | `npm test` | 11 files, 51 tests passed |
| Frontend build | `npm run build` | passed |
| Rust format/lint/tests | `cargo fmt --check`, `cargo clippy --all-targets -- -D warnings`, `cargo test` (GNU tweaks) | clean / clean / 18 passed |
| PR checks | every merged PR for this release line (code and docs) | all green, including required `tests` |
| Installer signature | minisign verification with configured public key | verified; local installer hash matches the published asset |
| Installed setup window | Playwright over CDP on the installed build | banner button opened `/setup`; shell log shows window created and navigation requested |
| Model download | Videos profile through the in-app setup window | Qwen 2 VL 7B (4,683,072,416 bytes) + mmproj (721,032,672 bytes) + Whisper downloaded and checksum-verified; setup success; `/api/environment` reports `llamacpp_running=true`, `model_available=true`, `vision_models=["qwen2.5vl:7b"]` |
| Installed analysis | Playwright on Analysis with `play_pause_buttons.mp4` | 1 asset analysed and staged, result card shown, 0 console errors |
| Minimal setup + navigation pass | Playwright against the backend-served build | `/setup` has no sidebar/workspace/banners; sidebar switches measured 52–113 ms; 0 console errors |
| Early-click navigation pass | Playwright, clicks before idle preload completes | Hover-preloaded switches measured 42–85 ms; 0 console errors |
| Keep-alive + startup-error pass | Playwright against the backend-served build | Analysis source-tab state preserved across navigation; startup-error page shows Retry/Open Logs/Quit with no sidebar; 0 console errors |
| Download resume tests | `pytest tests/test_llamacpp_setup.py` | Range resume and keep-`.part`-on-failure covered |
| Installed launch + minimal setup | UIA + Playwright over CDP on the installed build | Main window visible immediately on launch (not offscreen); sidebar switches 40–100 ms; `/setup` has no sidebar links or workspace label; 0 console errors |

| Documentation checker | `python scripts/check_doc_links.py` | passed (32 files, 64 links, 23 CLI flags, 44 config keys); broken-link negative case exits 1 |
| Browser break-it (ship run) | Playwright scripted checks against the backend-served build with AI ready | 14/14 passed including picker keyboard add, staging Delete/Ctrl+Z restore, and Settings typing undo; screenshots reviewed at 1440px and 960px widths |
| Emil skills pilot gate (PR #47) | `npx tsc --noEmit`; Vitest; `npm run build`; `ruff check .`; `py_compile`; doc checker; full pytest | all passed (467 Python / 51 frontend) — code-level verification only; no recorded visual/narrow-window human pass for the pilot |

No automated E2E suite exists; browser checks are manual/scripted Playwright runs (the ship-run script was a throwaway, not committed). Two blank-window defects were found by installed testing and fixed before the final build: external windows need an explicit navigate after the webview is ready, and the window must be built off the main thread on Windows.

## Pending / uncommitted

- No functional work pending in this document. Documentation-only updates land by pull request like everything else; the only outstanding checks are under "Waiting on the user".
- Gated pilot follow-ups (evidence-based, not started): a Staging interaction prototype only if a future audit questions the interaction model itself; a Sonner toast swap only if the patched custom toaster proves insufficient (try on a throwaway branch first); true cursor pagination for `/api/browse` only if server-side enumeration of a pathological folder ever matters (today's `limit`/`q` bounds payload and rendering).

## Waiting on the user

- Clean-machine first-run setup (in-app `/setup` window) with an empty `%APPDATA%\ai-media-renamer` and no network cache.
- Optional visual pass for the pilot: real long/unicode filenames and a many-row Staging scroll on a narrow (960px) window.
- The next release (or asset replacement) decision: PR #47's pilot is on `main` only and not in the published v2.2.6 assets. Version stays 2.2.6 until that decision.

## Warnings and hard stops

- No database, SQL migrations, cron schedules or live database exist.
- CI needs `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`; local updater key is `C:\Users\AMQB\.tauri\ai-media-renamer.key`.
- `main` is protected by the **Protect main** ruleset: pull request required, `tests` check required.
- Session restore returns staged assets and an asset count only — not the AI profile or settings.
- Because the version stays 2.2.6, existing installs do not auto-update; users must reinstall manually.
- Setup failures are in `cache\debug.log` and `logs\llamacpp_server.log`; the in-app page shows streamed progress events.
- `.doc` files now skip as unsupported by design (removed 2026-12-06; there is no `.doc` extractor). Do not re-add the extension without adding extraction.
- Sidebar collapse is session-only: the manual toggle does not persist across restarts, and auto-collapse re-applies below 1100px on each launch.
- The published v2.2.6 release assets still contain the ship-run build; the ship run and the Emil skills pilot (PR #47) merged to `main` only (no asset replacement for the pilot), so existing installs receive the pilot changes only at the next release/replacement decision.
- Deferred optional UI work from the ship audit (not done): in-app confirmation dialog (Settings still uses `window.confirm` for the one busy-update warning), shortcuts help popover, persisted window geometry, and splitting the `Analysis.tsx`/`Staging.tsx` monoliths. A lawyer review of the Community License is likewise optional before enforcement reliance.

## Release checklist (docs)

At each release, refresh the snapshots before publishing: README Highlights bullets, screenshots and `assets/demo.gif` if the UI changed, the `THIRD-PARTY.md` licence list (regenerate from package metadata), and the published installer filename/digest quoted in the README. These go stale silently — the v2.2.6 pass fixed a wrong installer filename (spaces vs dots), a React version, and a Node requirement that had each drifted unnoticed.

Also clean stale build output at each release (all gitignored, so `git status` never shows the growth): delete `src-tauri/target/debug/`, superseded `bundle/nsis/*-setup.exe(.sig)` files (keep the current version's pair), and retired PyInstaller work dirs under `build/` (keep `build_desktop`). A full `cargo clean` also wipes the release intermediates — only when a cold rebuild is acceptable. The 2026-12-06 cleanup along these lines reclaimed ~15 GB (14.2 GB of it `target/debug`).

## Git state to inspect first

`git status -sb` and `git log --oneline -15`. Expect a clean `main` whose tip is the latest PR merge.
