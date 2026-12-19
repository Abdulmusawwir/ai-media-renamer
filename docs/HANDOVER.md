# Handover — current repository state

Facts on disk, not conversation history. Read this before making changes.

## Current work

- **Modernization** is merged on `main` (PRs #53-#64): React 19.3, the committed opt-in browser E2E test (`tests/test_e2e_browser.py`), feature-module splits for `Analysis.tsx`/`Staging.tsx`, hover-preview de-duplication, the OpenAPI-generated TS client with drift guards, typed WebSocket events, and the incremental `engine.py` split (leaf modules with `engine` as the facade). The last leaf (`engine_providers`) is merged too, so the engine split is complete (547 passed / 3 skipped at the final merge). Framework decision: stay on React (Svelte/Solid evaluated in DECISIONS).
- **UX reliability pipeline** merged via PR #49: a combined UX/a11y/data-safety pass from a 20-agent audit plus assistant gap checks. It covers commit safety and receipts, staging autosave + draft persistence, analysis run resume after a dropped socket, the front-door/recovery states, keyboard/screen-reader work (grid semantics verified via the CDP accessibility tree; NVDA ear pass still pending), window geometry persistence, diagnostics bundle, browse paging/recursive search, native folder add, commit destination picker, bulk tags, and session settings restore.
- `main` is the v2.2.7 release line: v2.2.7 was tagged and published on 2026-12-19 (GitHub release with the signed installer, `.sig`, `CHANGELOG` and `latest.json`; the in-app updater offers it). It contains the 2026-12-06 ship run (PR #45), the Emil skills pilot (PR #47), the UX reliability pipeline (PR #49) and bring-your-own-model plus the prompt-quality pass (PR #70).
- **Bring-your-own local model and prompt quality** (PR #70): launcher profiles grouped per model with a vision override, a GGUF-metadata fit estimate with a calibrated per-asset time, model folders in Settings, external/remote server labelling, idle model unloading, exact-duplicate reuse, resumable runs, bounded preview memory, two-frame video analysis, a JSON repair retry and request timeout, and a shared prompt style whose deterministic rules (tags, name collisions) are enforced in code.
- Task complete: minimal setup window, visible launch, instant sidebar navigation, keep-alive pages, resumable downloads, custom setup title bar, an in-app startup-error page, the CI documentation checker, `.doc` removal, UI accessibility essentials, the collapsible sidebar, and the Emil skills pilot. Tray Show/Quit confirmed working by the user.

## Completed

- Modernization (2026-12-09/11, merged): React 19.3, a committed opt-in browser E2E check, the first `Analysis.tsx` and `Staging.tsx` feature-module splits, hover-preview de-duplication, the OpenAPI-generated TS client pipeline with drift guards, typed WebSocket events with a generated frontend union, and the incremental `engine.py` split: leaf modules `engine_text`, `engine_naming`, `engine_hashing`, `engine_sessions`, `engine_commit` and `engine_undo`, with `engine` kept as the facade (the providers leaf is the last one, in progress). Profiled on the real `D:\TestFootages` library (95 media files, 3.4 GB) - no further performance work justified. Framework decision: stay on React (Svelte 5/Solid evaluated in DECISIONS).
- UX reliability pipeline (`pipeline/2026-12-06`, merged via PR #49):
  - Commit safety: structured per-file results (`assets[]` alongside legacy `results[]`), every moved file (including metadata-failed ones) in the undo batch, rollback never overwrites a recreated original (suffix-or-skip, per-record completion, retryable partials, clear consumed-batch message), per-row errors for path-less rows, already-committed rows skipped, `POST /api/commit/preview` with predicted destinations/collisions/missing sources, an always-on confirmation dialog (Cancel first), stale-source warning, CSV receipt export, and undo history per batch.
  - Staging integrity: visible-order selection keyed on path/asset id, single-flight autosave with an honest status slot, disk-persisted draft (thumbnails excluded) restored at startup, hidden-row confirmations for delete/bulk/tag.
  - Analysis runs: `run_id` on every event, `asset_started`, honest cancel (terminal row with kept/failed/not started), concurrent-run guard, ETA, a WebSocket replay buffer with resume by `run_id`+`after_seq` (live-drop integration test), and the run-id staging probe as fallback.
  - Front door: setup Done/Failed states, in-place Models download polling, picker bulk add/clear, distinct error-vs-empty states, one-shot 401 refresh, persisted analysis settings/profile, filter-aware category chart, re-run failed only.
  - Keyboard/screen readers: labelled filename controls, skip link, heading focus on navigation, focus restore after delete/undo, shortcuts help (Staging + sidebar), grid semantics with roving tabindex and Shift/Space/Page/Home/End keys, chart text alternative. CDP accessibility-tree verification passed (1 grid, 4 rows, 18 gridcells, named region, DOM/AX selection agree, Enter/Escape round-trip).
  - Desktop/diagnostics: manual window geometry persistence in `desktop.json` (no new dependency; Rust unit-tested), silent startup update check, redacted diagnostics bundle copy, setup disk-space warning, browse `offset`/`recursive` search + Load more, native whole-folder add with recents from every add path, commit destination picker, bulk add-tag, session settings save/restore.
  - Fixed a real engine bug the locked-file test exposed: a failed move left a half-moved copy at the destination; `_commit_move()` now removes the partial copy before re-raising.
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
| UX pipeline backend | `python -m pytest -q` at the final pipeline head | 496 passed, 2 skipped |
| UX pipeline frontend | `npx tsc --noEmit`; `npm test`; `npm run build` | clean; 59 passed (12 files); build passed |
| UX pipeline lint | `ruff check .` on changed Python | clean |
| WS resume integration | live drop mid-run, then resume by `run_id`/`after_seq` | missed + live events replayed in seq order, no duplicates, ends at `complete` |
| Locked-file commit | Windows share lock held on the source during commit | failed per row, no stray copy, retry succeeds after release (found + fixed a real bug) |
| Preview race | destination created between preview and commit | commit lands suffixed; the racing file is untouched |
| Accessibility tree | Playwright + CDP `Accessibility.getFullAXTree` on the staging grid | 1 grid, 4 rows, 18 gridcells, region named, DOM/AX selection agree (2), Enter→field→Escape→row |
| Fresh-data-dir first run | backend with a temp `AMR_DATA_DIR`, real `%APPDATA%` untouched | default config loads, setup banner shows, staging grid renders, no console/page errors, no 960px overflow |
| Rust shell | `cargo check`; GNU `cargo test` harness | compiles; 20 unit tests passed (incl. geometry round-trip/validation) |
| Real-workload profile | `D:\TestFootages` (95 media files, 3.4 GB) through the real backend + Chromium, temp data dir | browse 37 ms · staging save 29 ms · slim load 24 ms / 22.5 KB · autosave 20 ms · first Staging row 264 ms (26 virtualized rows) · image thumb 93 ms · video thumb 623 ms (cached + de-duplicated) |
| Modernization frontend | `npx tsc --noEmit`; `npm test`; `npm run build`; `AMR_E2E=1 pytest tests/test_e2e_browser.py` | clean; 59 passed; build passed; browser journey passed on React 19 |
| API contract snapshot | `pytest tests/test_openapi_contract.py`; `npm run gen:api` + `git diff --exit-code -- src/api/schema.d.ts` | passes; CI step added to `tests.yml`. Regenerate after changing a server model: `python scripts/export_openapi.py` then `npm run gen:api` in `frontend/` |

| v2.2.7 release gate (2026-12-19) | `pytest -q`; `ruff check .`; `tsc --noEmit`; Vitest; `npm run build`; `check_doc_links.py`; `check_versions.py --tag v2.2.7` | 792 passed, 3 skipped; 124 frontend tests; all gates clean |
| v2.2.7 updater artifact | tag-triggered Build & Release workflow (tauri-action) with the rotated signing key | signed `.exe.sig` produced; `latest.json` signature matches the asset; 3 updater tests verify it against the pubkey |
| Real-model vision runs | 35B vision profile on real media (2026-12-18/19) | 26 overlays + 3 matrix + 3 evaluation assets analysed end to end; multi-frame input, metadata fit and launcher parsing exercised with the live server |
No automated E2E suite exists; browser checks are manual/scripted Playwright runs (the ship-run script was a throwaway, not committed). Two blank-window defects were found by installed testing and fixed before the final build: external windows need an explicit navigate after the webview is ready, and the window must be built off the main thread on Windows.

## Pending / uncommitted

- The UX reliability pipeline is merged (PR #49); its Gate B handover item is closed.
- Cross-drive commit leg: verified on 2026-12-18 on this machine (pytest base temp on D:, system temp on C:) - `test_cross_drive_commit_moves_file` passes.
- Dependency advisories are cleared: frontend now runs vite 6.4.6, vitest 5.1.2, react-router-dom 7.18.7 and @vitejs/plugin-react 4.7.0 (`npm audit`: 0). The Rust `glib` advisory is dismissed as not used (Linux-only GTK path in a Windows build).
- Gated pilot follow-ups (evidence-based, not started): a Staging interaction prototype only if a future audit questions the interaction model itself; a Sonner toast swap only if the patched custom toaster proves insufficient (try on a throwaway branch first); cursor-based `/api/browse` enumeration only if a pathological folder still matters (it now supports `limit`/`q`/`offset`/`recursive` with a scanned-entries cap).
- The NVDA/JAWS ear pass for the staging grid (human gate) remains open; grid semantics ship on the CDP accessibility-tree evidence with a recorded fallback.

## Waiting on the user

- Modernization continuation after the current branch: the remaining splits and contract work listed in `task.md` need only a go-ahead, not a design decision.
- NVDA (or JAWS) ear pass in WebView2 against the staging grid acceptance list: the only thing that can override the CDP-verified grid semantics (recorded fallback: native table semantics with labelled controls).
- Clean-machine first-run observations: the user already installed after clearing `%APPDATA%`, so real network/antivirus/WebView2 behaviour is theirs to observe; the fresh-data-dir run here used a temp `AMR_DATA_DIR` and never touched the real profile.
- Cross-drive commit run: done (see above).
- The next release decision was made: 2.2.7 shipped on 2026-12-19.

## Warnings and hard stops

- No database, SQL migrations, cron schedules or live database exist.
- CI needs `TAURI_SIGNING_PRIVATE_KEY` (the key CONTENTS, not a path) and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`; the local updater key is `C:\Users\AMQB\.tauri\ai-media-renamer.key`, rotated 2026-12-18 (the old key's password is no longer known, so only the new key can sign).
- `main` is protected by the **Protect main** ruleset: pull request required, `tests` check required.
- Session restore returns staged assets, an asset count, and the saved analysis settings (the profile plus the whitelisted settings are applied by the Sessions page; older session files without settings still load).
- Existing installs auto-update to 2.2.7 through the signed updater (the published `latest.json` signature matches the installer asset).
- Setup failures are in `cache\debug.log` and `logs\llamacpp_server.log`; the in-app page shows streamed progress events.
- `.doc` files now skip as unsupported by design (removed 2026-12-06; there is no `.doc` extractor). Do not re-add the extension without adding extraction.
- Sidebar collapse is session-only: the manual toggle does not persist across restarts, and auto-collapse re-applies below 1100px on each launch.
- v2.2.6 is superseded by v2.2.7, which contains the UX pipeline and the bring-your-own-model work.
- Deferred optional work (not done): the rest of the `Analysis.tsx`/`Staging.tsx` split (started), the `engine.py` package split, OpenAPI-generated TS types, typed WS events and the design-system pass (tracked in `task.md`), plus field-level autosave patches (whole-row patches are deliberate: payload is dieted and the transport is loopback). The in-app confirmation dialog, shortcuts help, and persisted window geometry from the ship audit are done. A lawyer review of the Community License is likewise optional before enforcement reliance.
- There is no telemetry, so "how often does a real user hit X" is an estimate from audits and tests, not measured usage; treat frequency-based priorities as accepted risk until real-user reports arrive. Diagnostics are opt-in: the user copies the redacted bundle from Settings into a bug report.

## Release checklist (docs)

At each release, refresh the snapshots before publishing: README Highlights bullets, screenshots and `assets/demo.gif` if the UI changed, the `THIRD-PARTY.md` licence list (regenerate from package metadata), and the published installer filename/digest quoted in the README. These go stale silently — the v2.2.6 pass fixed a wrong installer filename (spaces vs dots), a React version, and a Node requirement that had each drifted unnoticed.

Also clean stale build output at each release (all gitignored, so `git status` never shows the growth): delete `src-tauri/target/debug/`, superseded `bundle/nsis/*-setup.exe(.sig)` files (keep the current version's pair), and retired PyInstaller work dirs under `build/` (keep `build_desktop`). A full `cargo clean` also wipes the release intermediates — only when a cold rebuild is acceptable. The 2026-12-06 cleanup along these lines reclaimed ~15 GB (14.2 GB of it `target/debug`).

## Git state to inspect first

`git status -sb` and `git log --oneline -15`. Expect a clean `main` whose tip is the latest PR merge.
