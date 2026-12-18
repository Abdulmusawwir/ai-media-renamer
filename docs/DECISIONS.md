# Decisions

Current architectural and UI rules. These are facts for the next session, not suggestions.

## UI system

- `frontend/src/styles.css` `:root` holds the design tokens. New controls must use them rather than new hard-coded colours or spacing.
- Every page uses `frontend/src/components/PageHeader.tsx` for its title, description and optional action.
- Empty states must offer the next action, not just a sentence.
- Model availability is labelled "On server" or "Catalog" from `/api/environment`; never claim "installed" or invent sizes.
- Tooltips use max width and the side variant closest to free screen space; icon-only controls need one.
- Shared `.ui-*` classes are the preferred styling layer. Existing Tailwind markup is kept where it works; do not replace working page logic with new React primitives.
- `frontend/src/components/Tooltip.tsx` is the only app-level tooltip. Use it for icon-only controls and hints that need explanation. Do not rely on native `title` for new controls.
- Recharts' own `Tooltip` in `Staging.tsx` stays; it is a chart component, not an app tooltip.
- Reduced-motion preferences must be respected. `.ui-spinner` keeps a 2.4s rotation so progress is still visible.
- Empty and error states use `.ui-empty` and `.ui-inline-error` rather than page-specific text alone.
- Table containers use `.ui-scroll` for contained, styled scrolling.
- The Analysis page owns one primary action (Run). Source modes and advanced controls live behind small disclosures; results appear as cards, not only a log.
- Session "Restore" loads staged assets only. The server returns `{loaded, asset_count}`; settings restoration is deliberately deferred and must not be claimed.
- Per-file status is keyed by the full original path; `asset_error` now carries `path` as well as the basename `name`.
- `frontend/src/utils/relativeTime.ts` and `analysisResults.ts` hold the shared time and result/status helpers.
- The Tailwind theme uses `ok` for success; `success` is not a defined colour token.
- The setup engine installs the AI model before starting llama-server. Starting the server first left a fresh install with no GGUF to load.
- Setup UI is a standalone React route (`/setup`, outside the app shell) in a dedicated Tauri window, backed by `/api/setup/*` and the shared `bootstrap.run_setup_flow` engine. The Tk wizard is no longer the desktop path; cancelling is cooperative and never stops the backend or restarts the shell.
- The main window is shown as soon as it is created (the backend is already ready); it must not sit hidden in the tray waiting for the SPA.
- Lazy routes preload on idle and on sidebar hover/focus, and use a skeleton fallback, so sidebar switches do not flash a plain loading state.
- The desktop build script copies the installer to `dist\AI-Media-Renamer-<version>-setup.exe` so the setup file is not hidden next to the plain app exe in the bundle folder.
- Setup progress events are throttled (labels always; progress/info at most 1/s) so download logs stay readable.
- Main-app pages are keep-alive once visited (hidden, scroll restored per page); the Analysis keyboard shortcut ignores events while Analysis is hidden.
- AI readiness refetches on window focus/visibility so the banner clears after setup completes in the other window.
- Downloads resume from the `.part` file via Range requests; only checksum failures discard partial bytes.
- The setup window is frameless with an in-app title bar (drag region + minimize/maximize/close).
- Backend startup failures show the in-app startup-error page (Retry/Open Logs/Quit commands) in a dedicated window instead of a native dialog.
- The separate splash window was removed. Tauri's `frontendDist` points at the real SPA build (`../frontend/dist`), and both capability files include the `setup` window.
- When `/api/environment` says AI is not ready, the app shell shows a prominent banner with a one-click "Set up AI now" action (desktop invokes `run_setup`; browser links to Models).
- Setup failures are appended to `cache/debug.log`; server crashes are in `logs/llamacpp_server.log`.
- Setup reuses an existing local model instead of downloading one: the saved model first, then a capability-matched launcher profile, and `skip_models` (the "I already have llama.cpp" checkbox) skips the download entirely and skips the server start too rather than failing. A launcher profile is auto-selected only when its own `llama-server` exists, so flags tuned for another build cannot reach the bundled runtime; the Models page still lets a user pick one explicitly.
- Model activation is a background job; the app never stops a llama-server it did not spawn, and a failed load restores the previous `model` section. The fit estimate is advisory (never blocks) and derives a rough per-asset time from the fit level and weights.
- Model folders are edited in Settings against the existing `model_dir`/`scan_dirs` keys (no new config key). `PUT /api/config` validates only the keys in the patch: a non-existent folder is rejected with 400 naming it, while a stale path already in config never blocks an unrelated save. Rationale: a saved dead path looks like a working folder that silently finds nothing.
- Launcher profiles are grouped by `model_path` in the Models UI only (the API stays a flat list); the variant selector picks the script, and the vision override travels with one activation request (`ModelActivateRequest.vision`) instead of being persisted into config, so the next activation starts from what the model itself declares.
- The fit estimate reads GGUF metadata through `engine_gguf.py` (bounded to the header, never the tensor data: layer count, KV heads, key/value length, architecture, expert counts) and falls back to the size heuristic when unreadable. `_speed_hint()` constants stay as measured - they are calibrated on real runs (35B MoE mixed 85-112 s/image, 9B dense GPU ~20 s/document), not derived from the metadata.
- The local AI server is a resource holder, so an app-owned one is unloaded after 10 idle minutes (`model.llamacpp.idle_unload_seconds`, 0 disables): the watchdog stops it, `deps.llm_hibernated()` stops an immediate reload, and `run_analysis`/the model test route load it on demand. A foreign server is never stopped, and an analysis or activation in progress always counts as activity.
- Video analysis sends ONE frame, but not blindly the midpoint: `_best_frame_offset()` samples a few cheap low-resolution frames and keeps the most detailed one (standard deviation + a little brightness), because an overlay can be blank at its midpoint and would otherwise be described as "completely black".
- A failed AI analysis is retried once (0.5 s pause) in `run_analysis`, never extraction: a local-server hiccup is transient (2 of 26 assets failed once and succeeded on an identical rerun). `vision_not_supported`/`api_key_missing` are not retried (minutes wasted on a big model), and a pending cancel request suppresses the retry. A provider that raises is treated as a failed attempt, not an abort.
- Shared prompt rules (filename style, category hints) are appended by `get_active_prompt()` for media profiles only - never copied into the 9 profile prompts, so one edit reaches every profile. Text-only naming profiles (document/spreadsheet/audio) are excluded: background/hue/shape rules do not apply to them.
- Category guidance was improved instead of adding categories: every overlay family already has a home (wings/emblems -> abstract_art, glyph stickers -> animated_icons, smoke -> fire_smoke_explosions, ...), and a new category would fragment the 54-entry taxonomy for little gain.
- The speed hint's factors are calibration, not guesses: `mixed` is a range (4.0-5.25 s/GB) bracketing the measured 84-114 s per asset for a 21.7 GB 35B MoE on the RTX 5060 laptop (2026-12-18); `gpu` 2.5 rests on one 22.5 s document run and `cpu` 8.0 is uncalibrated. Re-measure before changing them.

- Filled primary/danger buttons use strong colour tokens (`--accent-2` resting / `--accent-strong` hover, `--danger-strong`) so white button text passes AA contrast (5.17:1 / 4.83:1); base `--accent`/`--danger` stay unchanged for text and icons on dark backgrounds, where they pass as text. The same hex values are duplicated in `frontend/tailwind.config.js` — keep the two token systems in sync when changing colours.
- The sidebar auto-collapses to an icon rail below 1100px (manual toggle overrides for the session only and is not persisted). The supported minimum width is the Tauri window `minWidth` of 960px; there is no narrow-viewport warning banner. Collapsed nav labels stay available to screen readers via `sr-only`.
- Ctrl+Z never hijacks editable fields (native text undo wins). On the Staging page it restores the last deleted batch (single-level undo, rows re-inserted at captured indexes); elsewhere it does nothing.
- Root `DESIGN.md` is the local UI rulebook (motion, worst-case-data robustness, performance), distilled from three vendored Emil Kowalski skills in `.opencode/skills/` (`review-animations`, `remove-animations`, `improve-animations`, MIT, pinned at upstream `f2a50de016` — see `.opencode/skills/PROVENANCE.md`). Adoption is selective by design: checklists and rules only, no wholesale skill install, no Claude plugin, no library swaps. `DESIGN.md` ranks below `prd.md`/`AGENTS.md`; on conflict (e.g. mobile/touch guidance vs the desktop-first PRD, or gentler reduced-motion vs the shipped blanket kill-switch) the local rule wins.
- Reduced-motion coverage includes JavaScript animation: `main.tsx` wraps the app in `<MotionConfig reducedMotion="user">` so Framer Motion honours the OS setting, on top of the CSS kill-switch (`.ui-spinner` still rotates at 2.4s so progress stays visible). Do not weaken the CSS blanket stance to match upstream skill advice.
- Keyboard-triggered and 100+/day surfaces (page switches, table data loads, staging delete/undo) carry no animation; entrances that remain are ≤200ms ease-out on the shared `--ease-out` token, animate only `transform`/`opacity`, and progress bars use `scaleX`. The sidebar `width` transition is a documented exception (no transform equivalent).
- Toasts live in `store.ts` stewardship: one root `<Toaster/>`, polite live region, stack capped at 5 with the oldest *non-error* evicted first (unread errors survive bursts), success/info auto-dismiss after 5s, errors persist until dismissed, exit faster than enter, z-ladder tooltip (50) < staging hover preview (60) < toaster (70). A Sonner swap was evaluated and deferred — only revisit on a throwaway branch if the patched toaster proves insufficient.
- Staged-row identity is `original_path || asset_id || original_name` everywhere selection, delete/undo capture, and bulk edit need it (`Staging.tsx`, `POST /api/staging/bulk`): same-named files in different folders are distinct rows. CSV export carries an optional trailing `original_path` column; the import route stamps path-less rows with a unique `asset_id`. Bare-name bulk matching exists server-side only as a legacy fallback.
- Long lists are capped, not rendered whole: DOM rendering caps at 500 rows/cards with explicit expand controls (folder picker, Analysis selected files/results), virtualized Staging rows stay single-line or measured, and `GET /api/browse` supports optional `limit`/`q` with additive `total_*`/`truncated` fields (no-limit callers unchanged). Long names middle-truncate end-preserving (`middleTruncate()`) with the full text available on hover/`title`.

## UX pipeline (2026-12-06/07, branch `pipeline/2026-12-06`)

- Disconnect recovery is layered: the socket first resumes by `run_id` + last `seq` (the server keeps a capped, thumbnail-stripped replay buffer of the current run and routes live events to the current subscriber), and only when resumes fail does the client fall back to probing `GET /staging` by run id. The original D3 decision (probe, not replay) was revisited at the user's request; the probe remains the safety net, and a resume never re-sends the file list (that would start a second run).
- Terminal run state and the staging draft are written *before* the terminal event (`complete`/`cancelled`) is emitted, so a client that probes on receipt always sees the final state and the busy flag clears immediately after the event.
- Window geometry is persisted manually in the shell's `desktop.json` (size/position/maximized, sanity-checked on restore, throttled while dragging, forced on close/hide/destroy) instead of adding a Tauri window-state plugin: no new dependency, and the file already exists for `close_to_tray`.
- Autosave sends whole-row patches, not field-level diffs: the payload is already dieted (thumbnails stripped) and the transport is local loopback, so field-level patching would add merge complexity for no measurable gain. Revisit only if a remote/LAN deployment makes payload size matter.
- Staging grid semantics ship on the CDP accessibility-tree evidence (one grid, named rows, selected states, Enter/Escape round-trip) with the NVDA ear pass still a human gate; if that pass fails, the recorded fallback is native table semantics with labelled controls.

## Modernization (2026-12-09)

- **Frontend framework: stay on React.** Svelte 5 and Solid were evaluated as rewrite targets. Their real advantages (fine-grained reactivity, smaller runtime, less boilerplate) do not move this product's bottleneck: Staging is virtualized and AI analysis dominates wall-clock time. Against them: the support ecosystem here is React-first (TanStack adapters, Recharts, Framer Motion), all 12 frontend test files use React Testing Library, AI-assisted development is more reliable in React, and an installed desktop app gains almost nothing from a smaller bundle. A rewrite would also re-earn years of accumulated bug fixes. Revisit only with a measured one-page prototype, never as a big-bang rewrite.
- **Real-workload profile (D:\\TestFootages, 95 media files / 3.4 GB, temp data dir):** browse root 37 ms; browse with limit 28 ms; recursive search 24 ms; staging PUT (95 rows) 29 ms; slim GET 24 ms / 22.5 KB; autosave PUT 20 ms; Staging first row 264 ms with 26 DOM rows (virtualization working); image thumbnail 93 ms; **video thumbnail 623 ms** - the only slow path, mitigated by the existing cache plus in-flight request de-duplication. No bundle or rendering optimization is justified by these numbers.
- `engine.py` splits leaf-first while `engine` stays the facade: extracted modules hold code that does not read rebindable config globals (the first is `engine_text.py`, document text extraction), and `engine` re-exports their names by assignment so `engine.*` callers and monkeypatch-based tests keep working. Config-dependent subsystems move only when they accept the current values as parameters, because `reload_config()` rebinds module globals.
- WebSocket events are contract-typed too: `server/events.py` holds one pydantic model per event (the single source of truth), `run_analysis` validates every emitted event and only logs a warning on drift, and `frontend/src/api/wsEvents.ts` is generated from the same models (`scripts/export_ws_events.py`) with a pytest snapshot. The frontend keeps a permissive payload type for incremental reads while its `type` parameter uses the generated literals; full discriminated-union adoption in the page handlers is the follow-up.
- API types are generated, never hand-mirrored: FastAPI's OpenAPI schema is exported to `frontend/openapi.json` (`scripts/export_openapi.py`), `openapi-typescript` generates `frontend/src/api/schema.d.ts` (`npm run gen:api`), and CI fails if the committed types are stale. Response models use required fields (no defaults) so generated TS properties are not optional; routes returning `dict` must gain pydantic models before their endpoints benefit. `GET /api/browse` is the first fully wired endpoint - the rest follow the same template.
- React 19 is the current major; the upgrade needed one `cloneElement` typing fix and `act`-wrapped timer tests, and the React 19 type packages. No React Compiler adoption yet (it would add build complexity for motion/state code that is not measurably slow).

## Security triage (2026-12-09)

- Code scanning alerts are triaged by category, never bulk-dismissed silently. Path-injection alerts on commit/staging/browse/analysis are dismissed "won't fix" with a threat-model comment: this is a local single-user file manager operating on paths the authenticated user chose (no privilege boundary). Session-file alerts are dismissed as false positives citing the existing traversal/symlink guards and their tests.
- Two alert classes were fixed for real instead: the thumbnail endpoint now only serves files already in staging (it was a read-any-file oracle), and commit/rollback route errors return a generic message with the exception type while the detail goes to the app log (stack-trace exposure).
- Command-line-injection alerts: subprocess runs with `shell=False`, a fixed executable and list arguments, so the tainted value is only a path argument; dismissed "won't fix" with that reasoning, to be revisited if the executable ever becomes configurable.
- Dependency alerts: `npm audit fix` in `frontend/` addressed the in-range npm issues first; the remaining majors then landed as a dedicated upgrade (vite 6.4.6, vitest 5.1.2, react-router-dom 7.18.7, @vitejs/plugin-react 4.7.0 - plugin-react 5+ requires vite 8, so 4.7 is the correct pairing with vite 6), bringing `npm audit` to 0. Verified with tsc, 59 Vitest tests, the production build, and the fresh-data-dir Playwright run. Rust: `cookie` bumped to 0.18.3; `glib` stays 0.18.5 because Tauri's GTK stack pins it (Linux-only path; the advisory fix needs a gtk-rs 0.20 major).

## Repository and release

- `main` is protected by the GitHub ruleset **Protect main**: changes arrive by pull request and the `tests` check must pass.
- Local checkpoint commits on `pipeline/<date>` branches (the November 2026 pipeline checkpoints still exist on the remote) are permitted only after Gate A approval; pushing and deploying are never implied. Current work uses short-lived feature/docs branches into `main` by pull request.
- Release v2.2.6 exists on GitHub; its installer, `.sig`, and `latest.json` assets were replaced with the final v2.2.6 build at the user's explicit instruction not to bump the version. Check the release assets for the current file. Because the version did not change, existing installs do not auto-update and must reinstall manually.
- No database, migrations or cron schedules exist in this project.

## Documentation and history

- `docs/HANDOVER.md` is the live handover and this file is the live decision record; `docs/README.md` indexes both. Everything under `docs/superpowers/` is a dated historical record of the v2.2.0 desktop work: read its top "current implementation" banner for what changed, do not treat its splash/Tk-wizard design as current, and do not rewrite its body — add a dated banner instead. If a historical record disagrees with HANDOVER or this file, the live documents win.
- The supported install path is the NSIS installer (also copied to `dist\AI-Media-Renamer-<version>-setup.exe`). The plain `ai-media-renamer.exe` in build output folders is the app binary, not an installer and not a supported portable build, even though it can run from that folder; user data still lives under `%APPDATA%\ai-media-renamer`.

## Why these choices

- Refining the existing dark palette preserves continuity with the shipped sidebar.
- CSS classes and one tooltip component give a consistent look without the churn and risk of replacing six pages' working controls.
- Medium density keeps tables scannable in a working tool.
