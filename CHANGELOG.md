# Changelog

## [Unreleased]

### Prompt and naming refinements
- **Filler words are dropped:** `media_asset`, `asset` and `archive` join the generic list for tags and names (`stream` stays - a smoke or water stream is a real subject).
- **Electricity gets a home:** a category hint routes electric arcs, lightning, plasma and energy waves to `abstract_art` instead of `fire_smoke_explosions`.
- **Cyan vs blue is no longer a confident conflict:** real frames measured cyan at 172-204 degrees and blue at 214-221, so the two overlap; the pair no longer produces a review reason.
- **Most meaningful subject:** when several objects share the frame, the name follows what the scene is about rather than the largest object.
- **Non-English audio is flagged in the app, not only in the log:** `model.whisper_model` (default `base`, now also chooseable in Settings) can be raised for better transcription; when a small size transcribes non-English speech, Analysis warns before the run and the staged row carries a Review badge. Scanned PDFs named from rendered pages and PDFs with almost no readable text get the same visible treatment.

### Analysis quality follow-ups
- **Names lose their category words:** a staged name that repeats its category (`purple_light_particles` in particles_dust) is cleaned in code (`purple_light`) with a review reason; guarded so a name never drops below two words.
- **The colour check is confident:** the dominant colour comes from a weighted hue histogram and is only reported when one hue family clearly wins, so mixed frames no longer produce a false flag, and a name listing several colours (`red_pink`) is not flagged when any of them matches.
- **Prompt rules:** no invented place names, no invented objects in near-empty frames, subject-first word order, and no meaningless numbers in names.
- **Time estimate from real footage:** the per-asset hint is now a measured mean with its spread ("~2.5 min per asset (1-6.5 min)" for the 35B on this laptop), shown as "Estimated" with a note that a faster GPU finishes sooner.
- **The resume journal stays small:** the input list is written once and a ~78-byte state file is rewritten per asset, so a 10k-file run writes about 2 MB instead of ~13 GB.
- **Two strong colours and the raw reply:** a gradient can report both hue families (pink and cyan), a name matching either is not flagged, and rows with review reasons show the model's raw reply in the run log.
- **HEIC stills when Pillow can read them:** the image path falls back to Pillow (with an optional pillow-heif opener), and long-path extraction was verified to already work on Windows.
- **Shared table shell:** Staging uses the shared table constants, and `DESIGN.md` now has the primitives inventory.
- **HEIC photos decode reliably:** `pillow-heif` is bundled with the app, so `.heic` iPhone photos are read through Pillow when FFmpeg cannot decode them (verified inside the frozen backend, not just from source). Pillow moved to 13.0.0.
- **Video frames are a setting:** 1-5 frames per video in Settings, defaulting to Auto (1-4 from your VRAM, RAM when there is no GPU) with an explicit override, the trade-off spelled out, and a rough run cost shown on the Analysis page before you start.

## [2.2.7] - 2026-12-19

> Note: the entries under Modernization, Security triage and UX reliability pipeline accumulated while the version number stayed at 2.2.6 across asset replacements; 2.2.7 is the first release that carries all of them.

### Bring your own local model (PR #70)
- **Use a model you already have:** the Models page lists GGUF files and every usable llama.cpp launcher script with one click to load it. Your script's model, projector, context size, GPU layers, MoE and cache flags carry over; the app only takes over the model, projector, alias, context, host and port arguments, and always binds `127.0.0.1`.
- **Launchers are read the way they are written:** cmd `set`/`%VAR%`, PowerShell `$env:VAR =`/`$VAR` with the `&` operator, bash `export`/`$VAR`, `^`/backtick/`\` continuations, `--flag=value`, and quoted paths with spaces.
- **Setup stops pushing downloads:** if you already run llama.cpp, setup configures one of your models (or skips the model download when you ask) instead of fetching several GB. A first run that finds nothing usable still installs the catalog model as before.
- **Fit estimate before loading:** the app compares the model size plus a context allowance against your VRAM/RAM, labels it GPU / mixed / CPU / too large, and shows a rough per-asset time so a 20 GB model is not picked for a 500-file folder by accident. It never blocks a load.
- **Background activation with rollback:** loading runs as a job you can watch (a 20 GB model takes minutes); if it fails, the previous model is restored and the server log is shown.
- **Replies that no longer break:** truncated answers are retried with a larger budget, reasoning models that answer with empty content are retried with thinking disabled, and a text-only model given an image now says to pick a Vision model instead of showing a server error.
- **Model folders from Settings:** the Models folder and extra search folders are editable in Settings (with the native folder picker in the desktop app) instead of only in `config.json`; a folder that does not exist is refused with the offending path named, so a typo never becomes an invisible dead entry.
- **Grouped launcher rows and a vision override:** one row per model file with a variant selector (context size, vision, source script) instead of one row per script, and a "Reads images" checkbox for models with built-in multimodal support but no separate projector.
- **Fit from the model's own metadata:** the estimate now reads the GGUF header (bounded, never the tensor data) for layer/KV-head counts, architecture and expert counts, computes the real KV cache for the chosen context (honouring quantized KV flags from your launcher), and names MoE models. Unreadable files keep the old size-based guess.
- **Elapsed time on the running asset:** the Analysing badge counts seconds, so a slow vision call on a big model no longer looks hung.
- **The model is unloaded when idle:** an app-owned llama-server is stopped after 10 minutes without analysis or activation (`model.llamacpp.idle_unload_seconds`, 0 disables), giving its VRAM/RAM back; the next run loads it again. A server you started yourself is never touched.
- **Wizard parity and cleanup:** the legacy Tk wizard gets the same "I already have llama.cpp" option, and the permanently-zero `confidence` field was removed from analysis results.
- **A failed asset is retried once:** a transient AI failure (local server hiccup, raised connection error, unparsable answer) is retried after half a second before the asset is reported failed. Permanent errors (no vision support, no API key) and a pending Stop are not retried, and extraction is never repeated.
- **One shared prompt style:** every media profile gets the same filename rules (never repeat the category in the name, no "fx" or background filler, only shapes the frame shows, real hue words like pink/cyan/teal) and category hints, appended in one place instead of edited into nine prompts.
- **Honest speed hint:** the per-asset estimate is a calibrated range from real runs ("~1.5-2 min per asset" for the 35B) instead of an optimistic single number.
- **Maintenance:** the bundled `config.default.json` prompts were mirrored from `config.json`, so a fresh install or config recovery gets the same prompt text.

### Analysis, scale and wider machines (2026-12-19)
- **Two frames per video:** the clip is split into windows and the most detailed frame of each is sent as its own image (default 2, `preview.video_frames`), with a one-frame fallback for servers that accept a single image. Motion overlays are no longer described from a single possibly-blank frame.
- **Resume an interrupted batch:** a run journal records the inputs and progress; after a crash the Analysis page offers Resume (remaining files, changed files counted) or Discard.
- **Exact duplicates are analyzed once:** identical files share one AI call, the copies are staged with a `_dupN` suffix and a review reason.
- **Review reasons:** an amber Review badge flags a colour that disagrees with the frame, an almost empty frame, or a duplicate.
- **Bounded memory:** retained previews are capped (measured: 5000 rows x 200 KB went from 1.0 GB to 40 MB) and the Analysis result list keeps the newest 1000 cards.
- **Better replies:** a malformed answer is repaired once with the parse error, and each request has a configurable timeout (`model.llamacpp.request_timeout_s`, default 900 s) reported readably.
- **Model picker:** GGUF architecture, experts and trained context are shown, with a warning when a launcher asks for more context than the model was trained for; external and remote servers are labelled and never restarted; the page's duplicated provider/context/model blocks are gone.
- **Vision pre-check:** a batch containing images is blocked up front, with a link to Models, when the active model cannot read images.
- **Wider machines:** model discovery covers macOS/Linux locations, launcher scripts are read whatever their encoding (UTF-16 BOM, cp1252), HEIC/RAW/TIFF extraction failures say what to convert instead of a bare "extraction failed" (and the HEIC wording now distinguishes a missing decoder from a bad file), long-path moves work on Windows even with LongPathsEnabled off, macOS NFD filenames compare correctly, and a disconnected mapped drive no longer crashes model discovery.
- **`scripts/model_matrix.py`:** the model-comparison harness (profile match, per-asset timings, JSON report, `--dry-run`) is now a documented repo tool.
- **Prompt quality pass:** one shared style block covers multi-frame wording, filename alphabet and length, tag rules, topic/description roles and a self-check; real bad-to-good examples and one-line definitions for the confusable categories; the category list is sent once; the false "no humans or animals" premise became describe-without-identifying; the JSON repair prompt names the expected keys.
- **Rules enforced in code, not just asked:** tags are normalised (lowercase, unique, max 8, no category words or filler) and staged names are de-collided per run (`_2`, `_3` with a review reason).
- **Traceability and evaluation:** every run logs a prompt fingerprint, `scripts/prompt_eval.py` scores outputs against deterministic invariants, and failed or flagged assets log the model's raw reply.

### Modernization
- **React 19:** `react`/`react-dom` upgraded to 19.3 (with the React 19 type packages). One `Tooltip` `cloneElement` typing fix and two fake-timer tests wrapped in `act`; all 59 frontend tests, the type check, the production build and the browser journey pass.
- **Committed browser E2E check:** the repeated throwaway Playwright journeys are now `tests/test_e2e_browser.py` (opt-in with `AMR_E2E=1`): fresh temp data dir, staging grid accessibility tree, keyboard selection, edit/Escape round-trip, and the 960px overflow check.
- **Hover previews de-duplicated:** sweeping the pointer over a row while its video frame is still extracting no longer queues duplicate FFmpeg jobs for the same file (measured: a video thumbnail takes ~0.6 s on a real library; images ~0.1 s).
- **Engine split (facade pattern):** text extraction (PDF/DOCX/XLSX/CSV/PPTX/plain/RTF), naming helpers, hashing/duplicate detection, session files, the commit pipeline and the undo log now live in focused `engine_*.py` modules; `engine.py` stays the facade re-exporting them and passing current config values at call time, so profile changes and reloads still apply.
- **More typed API responses:** staging, environment, models and session list/load now have pydantic response models, with the frontend types generated from them.
- **UI primitives:** the duplicated inline error+retry row and compact secondary button are now `InlineError` and `SmallButton` (`frontend/src/ui/`), extracted with no visual change.
- **Typed WebSocket events:** the analysis stream's nine event shapes are pydantic models in `server/events.py` (validated on every emission, warn-only), and the frontend union at `src/api/wsEvents.ts` is generated from them with a snapshot test.
- **Typed API contract:** the frontend's browse types are now generated from the backend's OpenAPI schema (`openapi.json` → `schema.d.ts`), with a pytest snapshot plus a CI step that fail when the backend contract or the generated types drift. `GET /api/browse` is the first endpoint wired; others follow the same template.
- **Profiled on a real library** (95 media files, 3.4 GB): browse 37 ms, 95-row staging save 29 ms, slim staging load 24 ms, first Staging row 264 ms with 26 virtualized DOM rows. No performance work was warranted beyond the hover de-duplication.

### Security triage
- **Thumbnail endpoint hardened:** `/api/assets/thumbnail` now only reads files already in staging instead of any local path (it existed for Staging hover previews, so the wider access was unnecessary).
- **Commit/rollback errors no longer echo raw exception text** to the API client; the detail is logged and the response carries the exception type only.
- **Dependency updates:** `frontend/` upgraded to vite 6.4.6, vitest 5.1.2, react-router-dom 7.18.7 and @vitejs/plugin-react 4.7.0 (`npm audit`: 0 advisories); `cookie` bumped to 0.18.3 in the Rust lockfile; the `glib` advisory dismissed as not used (Linux-only GTK path).

### UX reliability pipeline (merged via PR #49)
- **Commits are safer and more honest.** Every file gets a structured result (committed / moved but metadata failed / failed with a plain-English error). Undo records every file that moved, even when its metadata write failed. Rollback never overwrites a file recreated at the original path (it suffixes and says so), partial rollbacks can be retried, and a batch that was already consumed says so clearly. Rows already committed are skipped and reported. A confirmation dialog shows the exact destinations (with predicted collisions) before anything moves, Cancel is focused first, and a source file changed since analysis is flagged with a warning. After committing you get a summary card, a CSV receipt export, and an undo-history list per batch.
- **Staging can no longer lose your edits.** Autosave is single-flight with a visible state (Saving / Saved / Unsaved / failed with Retry), and the staging draft is written to disk (without thumbnails) so a backend restart no longer silently discards "saved" work. Selection keys on the full path, shift-select follows the visible order, and bulk/delete actions warn before touching rows hidden by a filter.
- **Analysis survives a dropped connection.** Each run has an id and every event a sequence number; a lost socket reconnects and replays only the missed events (falling back to a run-id staging probe for expired history) instead of starting a second run. Cancel is honest ("stopping after this file", with a final kept/failed/not-started row), a second concurrent run is refused, an ETA is shown while running, and failed files can be re-run alone.
- **The front door explains itself.** Setup shows real Done/Failed terminal states, model downloads poll in place with progress and Retry, the picker has bulk add/clear, empty vs error states are distinct on every page, an expired token refreshes once and retries, and analysis settings plus the profile persist across restarts.
- **Keyboard and screen readers.** Filename-bearing controls have labels, a skip link exists, focus moves to the page heading on navigation (and back after deletes/undo), a shortcuts reference is available from Staging and the sidebar, the staging grid ships grid semantics (verified through the Chromium accessibility tree: roles, row names, selected states, Enter/Escape round-trip), and the category chart has a text alternative.
- **Desktop and diagnostics.** The main window remembers its size, position and maximized state (manual persistence in `desktop.json` - no new dependency). A silent startup update check toasts when an update exists. Settings can copy a redacted diagnostics bundle. Setup warns when the drive lacks space for the chosen downloads. The folder picker pages and searches subfolders; Analysis can add a whole native folder; Commit can target a chosen destination folder; Staging can bulk-add a tag; and saved sessions restore their analysis settings.
- **Fixed:** a failed move (e.g. source file open in another app) used to leave a half-moved copy at the destination - the copy is now removed so the row honestly stays failed and can be retried.

### Emil skills pilot (PR #47, on `main` — pending next release)
- **Less, calmer motion.** Page-card entrance stagger and table-row/result fade-ins were removed, entrances were shortened to 200ms on a shared ease-out curve, progress bars now animate with a GPU-friendly transform instead of layout width, and JavaScript animation now honours the OS reduced-motion setting (previously only CSS did). Buttons gained a subtle press feedback; tooltips appear instantly when sweeping across controls.
- **Toasts are tidier:** capped at five, success/info dismiss automatically, errors stay until dismissed so diagnostics can be read, and the cap never evicts an unread error to make room.
- **Same-named files can no longer be edited together by accident.** Staging selection, delete, and bulk category now act on each file's full path (CSV exports also carry `original_path`; legacy CSV imports without a path get a unique per-row identity), so `clip.mp4` in two folders stays two distinct rows.
- **Huge folders stay usable in the picker:** listings are capped server-side with real totals shown, long names are middle-truncated with the full name on hover, and typing in the filter searches the whole folder on the server when a folder exceeds the first page.
- **For contributors:** three upstream agent skills (Emil Kowalski's animation review/removal/audit skills, MIT) are vendored pinned under `.opencode/skills/` with provenance, and root `DESIGN.md` records the local UI rules distilled from them (ranked below `prd.md`/`AGENTS.md`). No new app dependencies.

### Added
- **Collapsible sidebar** — below 1100px the sidebar becomes an icon rail (manual toggle per session), so the app is fully usable at its 960px minimum window width with no narrow-width warning.
- **Staging undo** — Delete still removes selected rows, and **Ctrl+Z now restores the last deleted batch** (single level). Ctrl+Z while typing in a text field once again undoes typing instead of being intercepted.

### Changed
- **Legacy `.doc` files are no longer recognised as documents.** There was never a `.doc` text extractor (only `.docx`), so such files failed mid-analysis; they are now skipped cleanly as unsupported. `.docx` handling is unaffected.

### Fixed
- **Button contrast** — filled primary/danger buttons now use darker strong shades so their white text meets WCAG AA contrast.
- **Screen-reader announcements** — toasts announce politely, and both progress tracks expose proper `progressbar` values.

### Reliability
- **Fix: updater failures were reported as "up to date".** `desktop.checkForUpdate()` now propagates errors (including a bad signature or offline endpoint), the Settings page shows them in the error state, and install no longer performs a second check that could change the approved version. Added signature-tamper and error-formatting tests.
- **Fix: web commits landed in the server's working directory.** `POST /api/commit` defaulted `target_dir` to `"."` and the UI never sent one, so staged files were moved to whatever directory the backend was started from. With no `target_dir` the route now commits each asset in place next to its original file, matching the CLI; an explicit `target_dir` still moves everything into that folder.
- **Fix: web commits could not be rolled back.** The server route never wrote an undo batch, so "Rollback last batch" reverted an older CLI batch (or nothing). Successful server commits are now logged with per-asset original/new paths and injected metadata keys.
- **Fix: batch commit results could be misaligned.** `execute_commit_batch()` now returns one result per input asset in input order, even when some assets fail.
- **Fix: RTF control words and font tables leaked into AI prompts.** RTF text now has destination groups dropped and escapes decoded; legacy-encoded Markdown/TXT no longer turns an em dash into U+FFFD.
- **Fix: the AI server could stay dead after a mid-session crash.** A 15 s watchdog restarts a llama.cpp server this backend owns; foreign servers are never touched.
- **Fix: `/health` was mistaken for full readiness.** The sidebar now reports tools, AI server and model separately, and startup writes a single `startup summary:` log line.
- **Changed:** route pages are lazy-loaded (main bundle ~34 kB), and `scripts/dev-all.ps1` starts the full local stack in one command. A regression test covers config/session/undo survival across an in-place upgrade.

## [v2.2.6] - 2026-12-05

### Changed
- Modernised the interface with shared design tokens, consistent buttons, accessible tooltips, standard empty/error states, reduced-motion support and responsive table polish.
- Guided Analysis flow: source switcher (Files/Folder/Recent), live result cards, per-file status, More options disclosure and auto-profile chip.
- Actionable empty states, last-run line, one-click session restore and feedback on every action.
- Removed the duplicate PyInstaller install from the CI and desktop build script.

### Fixed
- Fixed session restore to use the session filename, and per-file status to use the full path so same-named files stay separate.
- Fixed first-run setup: the model is installed before the server starts, failures are logged, and the app offers a one-click 'Set up AI now' action.
- Setup now runs in a styled in-app window; the Tk wizard and splash window were removed, and cancelling no longer restarts the app.
- Minimal setup window without the app sidebar, the main window shows immediately on launch, and sidebar switching is instant (idle/hover-preloaded routes).
- Keep-alive pages with scroll restoration, AI status refresh on window focus, resumable downloads, a frameless setup title bar, and an in-app startup-error page.

## [v2.2.5] — 2026-11-26

### Fixed
- Rollback now works on machines without ExifTool when the commit had no metadata tags to strip.
- Removed the orphaned `setup_llama.py` one-shot installer.

## [v2.2.4] — 2026-11-26

### Changed
- Added automatic checks for proposed changes and pushes to `main`, made the desktop build script the single safe entry point, added frontend tests, and fixed the brief "AI server not ready" flash at startup.

## [v2.2.3] — 2026-11-26

### Fixed
- Updater failures (bad signature, offline endpoint) are now shown as errors instead of "up to date"; install no longer performs a second check that could change the approved version.

## [v2.2.2] — 2026-11-26

### Fixed
- Close-to-tray now applies only to the main window. The splash is closed normally by `desktop_ready`, so the "still running in the system tray" notification can no longer fire during startup or setup restarts.

## [v2.2.1] — 2026-11-22

### Fixed
- Closing the window with "close to tray" enabled no longer shows a modal "still running in the system tray" dialog; the app hides silently and still logs the event.

### Verified
- Published release with installer, signature and `latest.json`; a real 2.2.0 → 2.2.1 in-app update installed and relaunched successfully.

## [v2.2.0] — 2026-11-22

### Added
- **Desktop app:** signed Tauri v2 shell with a per-user NSIS installer, tray with close-to-tray, native file/folder pickers and drag-and-drop, and in-app signed updates. Browser and CLI modes are unchanged.
- **AI server auto-start:** the backend warms a loopback llama.cpp server at startup when a GGUF is configured; it only stops a process it spawned.
- **LAN auth now covers reads:** with `AMR_AUTH_ENABLED=1`, every `/api/*` route requires a bearer token, not just mutating ones.
- **Folder picker can navigate by pasted path** and starts at the user's home folder.

### Fixed
- **Desktop commands were blocked by the Tauri ACL.** Custom commands were registered in Rust but not granted to the webview; `desktop_ready`, second-instance paths and Settings actions now work, and startup no longer waits 10 s for the fallback.
- **Backend shutdown could kill another process's llama-server.** Shutdown now stops only a server it spawned.
- **Missing-file errors were ambiguous.** Analysis now repairs cosmetic path noise and reports the exact resolved path.
- **Version chip could show a stale `v2.0.0`.** `/health` is now proxied in Vite dev and the chip only renders a real version.
- **Drag-and-drop in a browser silently produced unusable paths.** Pathless drops are rejected with a clear message; the folder browser is the supported web path.
- **llama.cpp model resolution** no longer doubles `/v1` in the base URL or sends Ollama-style model IDs.

### Changed
- Frontend vendor code is split into separate chunks (main bundle ~63 kB); the PyInstaller spec and CI updater JSON are aligned with the NSIS bundle.

## [v2.1.0] — 2026-11-06

### Reliability
- **Fix: the CI-built exe shipped without the UI.** `build_v2.spec` bundles `frontend/dist`, but the release workflow never built the frontend — PyInstaller only warns and produces an exe whose `/` has no SPA. The workflow now runs `npm ci && npm run build` before packaging.
- **Fix: silent llama-server launch failure (issue #6).** `ensure_llamacpp_server()` combined `CREATE_NO_WINDOW` with `DETACHED_PROCESS`, which makes Windows ignore the no-window flag and can fail to open the exe; `stdin` was also inherited from a console-less parent. It now uses `CREATE_NO_WINDOW` alone, redirects `stdin`, and writes stdout/stderr to `logs/llamacpp_server.log` so a real crash is diagnosable.
- **Fix: analysis could "complete" with zero assets.** `run_analysis()` now fail-fasts with an error event when the local AI server is down, and the UI only navigates to staging when at least one asset was produced.
- **Fix: `127.0.0.1` vs `localhost` loads.** New `launch.py` binds both loopback families (Windows `IPV6_V6ONLY` means one `::` socket does not accept IPv4) and the frontend drops credentialed CORS requests.
- **Fix: missing `Path` import** in `server/routes/sessions.py` (ruff F821).

### Automatic profile routing
- Documents, spreadsheets, and audio are analyzed with `document_naming`, `spreadsheet_naming`, and `audio_naming` respectively, even when a visual profile is selected. Video/image keep the selection. Controlled by `prompt_profiles.auto_route` (default `true`) and applied per asset without persisting config changes. The routed profile is emitted as `asset.profile`.

### Packaging & cleanup
- **`build.spec` retired** — CI builds `build_v2.spec --noconfirm` and smoke-tests by booting the exe and polling `/health`.
- **Dead Streamlit UI removed** — `app.py` (2,149 lines) and its unused dependencies (`streamlit`, `plotly`, `pandas`, `pywebview`) are gone; `ruff check .` is clean.
- Documentation (`AGENTS.md`, `README_TECH.md`, `audit.md`) re-pointed at the v2 architecture.

## [v2.0.0] — 2026-08-22

### Rewrite: local-first React + FastAPI architecture
- **Streamlit UI replaced** by a `server/` FastAPI backend + `frontend/` React (Vite + TypeScript + Tailwind) SPA. `app.py` is removed; the engine (`engine.py`) and CLI (`cli.py`) are preserved unchanged in behavior.
- **llama.cpp is now the only AI runtime.** Ollama and all cloud providers are gone; a bundled `llama-server` + GGUF model is installed by the setup wizard. The local OpenAI-compatible server is the sole inference path.
- **New REST + WebSocket API.** `POST /api/analyze` (fire-and-forget) and `WS /api/analyze/stream` (live `extraction_progress` → `asset_analyzed` → `complete`/`cancelled` events with in-stream cancel). Routes for config, staging (CRUD/bulk/CSV import-export), assets, sessions, browse, environment, and models.
- **Optional LAN JWT auth.** `AMR_AUTH_ENABLED=1` + `AMR_JWT_SECRET` gate every mutating route (including `/analyze`); the WebSocket token-checks via a `?token=` query param. Off by default for the local/trusted-LAN flow.
- **Production hardening.** Static frontend served from `frontend/dist` via a catch-all mount registered *after* API routes (so `/health` and `/api/*` are never shadowed); per-IP rate limiting behind `AMR_RATE_LIMIT`; configurable strict CORS from `server.cors_origins`.
- **Model download.** `GET /api/models` + `POST /api/models/download` with background progress polling (`/api/models/{name}/download-status`); `engine.download_llamacpp_model` streams with SHA-256 verification.
- **Packaging.** `bootstrap.py` launches uvicorn; pip entry point, Docker multi-stage, `start.bat`, README rewrite.
- **Tests.** Backend unit/integration suite plus end-to-end API tests (REST smoke + mocked WebSocket analysis flow + auth enforcement) using FastAPI's `TestClient`.

### Bug fixes (found via the new e2e suite)
- `server/ws.py` `make_event()` no longer converts `dict` payloads (e.g. the `asset` object) into a list of keys — the WebSocket asset payload is now sent intact.
- `GET /health` was shadowed by the frontend static mount in production builds; the mount now registers last so `/health` and all `/api/*` routes win.
- The OpenAI client used for the local llama.cpp server now disables SDK retries and sets a bounded timeout, so `GET /api/models` returns `[]` promptly instead of hanging for minutes when the server is unreachable.

## [v1.7.0] — 2026-08-16

### Breaking Change: fully local & offline
- **Cloud providers removed** — `GeminiProvider`, `AnthropicProvider`, `GroqProvider`, and `OpenRouterProvider` are deleted from `engine.py`; the provider registry is now `ollama` + `llamacpp` only. `OpenAIProvider` (the OpenAI-compatible base) is kept solely as the local `LlamaCppProvider` engine. No API keys, no keychain, no cloud.
- **Keyring/API-key layer removed** — `save_api_key`/`load_api_key`/`delete_api_key`/`CURRENT_API_KEY`/`KEYRING_SERVICE` and `import keyring` are gone; `app.py` no longer renders the cloud caption, API-key input, keyring warning, or `has_key` badges. `get_provider`/`switch_ai_provider` (no longer takes `api_key`) and `_format_ai_error` are local-only; `check_environment()` no longer reports `cloud_configured`.
- **Config scrubbed** — `config.json` / `config.default.json` drop the cloud provider blocks, the `cloud` list, and the dead `preview.video_grid_tile` / `video_frame_count` keys; the missing `model.llamacpp` block was added back to `config.json`.
- **Dependencies trimmed** — `anthropic` and `keyring` (plus transitive `jaraco.*` / `more-itertools`) removed from `requirements.txt`, `requirements.lock`, `build.spec`, and `pyproject.toml`.
- **CLI crash fix** — `transcribe_audio` / `extract_text_from_file` were used but never imported (real F821 runtime `NameError` when analyzing audio/documents via CLI); `--import-csv` no longer requires a positional `dir` (defaults to the CSV's folder); `--categories-override` is validated as a string→string dict.
- **Tests** — `test_providers.py` rewritten for the local-only registry (cloud + keyring classes removed, LlamaCpp/OpenAICompat local tests kept); `test_setup.py` no longer expects `cloud_configured`. 298 passed, 1 skipped. Ruff down to 21 repo-wide findings (all pre-existing test E501), below the 27-engine/app/cli baseline.
- **Wave 3 hygiene** — `save_session` handles timestamp collisions (`_1`, `_2`, … suffixes); `load_session` / `list_sessions` tolerate malformed non-list/dict blocks instead of raising.

---

## [v1.6.4] — 2026-08-16

### Code Quality
- **Remediation Wave 2 (Medium backlog) complete.** Engine hardening: atomic `save_config` (temp + `fsync` + `os.replace`), import-safe `load_config` (`RuntimeError`, `CONFIG_LOAD_ERROR` + `_minimal_config()` fallback, `reload_config` keeps old config on failure), thread-safe lazy whisper-model load, provider selection respects `config.model.last_provider`, `validate_category` against the active categories, `sanitize_name` no longer strips `grid`/`sequence`, `.doc` handled truthfully (unsupported), Ollama/llama.cpp ports from config/env (`OLLAMA_HOST`, `model.ollama.base_url`), `ExifToolSession` raises instead of `print`+`sys.exit`, `tempfile.mkstemp` replaces `mktemp`.
- **Web app:** engine switch moved into an `on_change` callback (`_on_engine_change`, radio disabled during analysis), single `_reset_analysis_state()` helper shared by file-change / Clear All / session restore (also clears `analysis_index` + `duplicate_pairs`), Clear All no longer deletes saved sessions (explicit Delete control remains), `exif.close()` in a `finally`, stale upload `temp_dir` rmtree'd before re-extract, thumbnail decode + duplicate table behind explicit load toggles.
- **CLI:** argparse mutually-exclusive groups (`--export-csv`/`--import-csv`, `--rollback`/`--reset-config`), `--case-style` default synced to `DEFAULT_CASE_STYLE` from config.
- **Docs:** `REMEDIATION.md` Wave 2 marked DONE; `audit.md` notes updated; `task.md` repointed at Wave 3.
- Tests: 333 passing, 1 skipped (unchanged); ruff unchanged from pre-existing baseline (27 findings on engine/app/cli).

---

## [v1.6.3] — 2026-08-15

### Security
- **Supply-chain hardening for bootstrap downloads (Phase AI 20.1):** every binary the wizard fetches — FFmpeg, ExifTool, the llama.cpp runtime, and GGUF models — is now verified against its published SHA-256 digest before use. `download_file()` rejects plain-HTTP URLs outright and deletes any file that fails checksum verification. Digests come from the publishers themselves: gyan.dev's `.sha256` file for FFmpeg, exiftool.org's per-version checksums file for ExifTool, the GitHub release API `digest` field plus pinned fallback digests for llama.cpp, and HuggingFace LFS OIDs baked into the GGUF catalog. A build with no published digest is skipped, never installed.
- **Dependency audit (Phase AI 20.1):** `cryptography>=50.0.0` floor added for PYSEC-2026-3552 (transitive dep of pywebview); `requirements.lock` now freezes exact build versions.
- **Secret redaction everywhere (Phase AI 20.2):** API keys can no longer leak into exception messages, `log_event()` records, or `_format_ai_error()` output. Keys are registered in an in-memory secret cache and masked (including `?key=`/`api_key=`/`token=` query strings) before anything is logged or shown. The Configuration tab's read-only JSON view masks secret-looking keys (`api_key`, `token`, `password`, `*secret*`).
- **Keychain failures fail closed (Phase AI 20.2):** if the OS keychain is unavailable, the app never falls back to a plaintext file. A new health probe surfaces a clear sidebar warning and guarded error captions wherever keys are saved/read/switched.
- **Local server exposure (Phase AI 20.3):** the app now binds to `127.0.0.1` explicitly, so it is never reachable from the LAN by default. Opt in via `config.json` `server.lan_expose` (or the "Expose on local network" toggle in Configuration) — with an in-UI warning that LAN exposure has no authentication. Docker Compose host ports are likewise bound to loopback.
- **Input validation & injection (Phase AI 20.4):** all `unsafe_allow_html` call sites audited (static content only). CSV import/export neutralize spreadsheet formula injection (`=`, `+`, `-`, `@` leading cells) and reject path separators in imported filenames. Session restore schema-validates loaded JSON, drops malformed entries, and never follows symlinks. Staged filenames can no longer traverse directories on commit (`_safe_stem`).
- **Log path privacy (Phase AI 20.5):** absolute paths are redacted from JSONL logs by default (`config.logging.redact_paths`).

### Fixed
- **Cross-drive + race-safe commits:** `_commit_move()` falls back to copy+delete when `rename` fails across Windows drives and retries with a `_N` suffix on name collisions — shared by both commit paths. The `skip_rename` copy target is deduped too (no silent overwrites).
- **Rollback retained on partial failure:** a failed rollback keeps its undo-log batch so it can be retried.
- **`reload_config()` refreshed all globals:** text model, extensions, preview settings, profiles, and provider now update immediately after a config save.
- **Strict AI response parsing:** non-object JSON (`null`, arrays, bare strings) is rejected; `tags` must be a list.
- **ExifTool hardening:** reader-thread + 60s timeout prevents IPC deadlocks; `execute_batch()` returns one output per file; metadata-write failures are surfaced as `ERROR:...` instead of silently reported as committed.
- **Ollama health check:** vision-model detection now handles model objects via the same 3-branch extraction as `check_environment()`, with one retry on transient failures.
- **Keyring exceptions no longer crash the UI** (see Keychain failures above).

### Code Quality
- **28 new tests** (SHA-256 helpers, HTTPS enforcement, checksum handling, redaction, CSV formula injection, session schema/symlink, traversal lock-in, keyring probe); 333 total, all passing. Ruff unchanged (pre-existing baseline only).

---

## [v1.6.2] — 2026-08-08

### New
- **llama.cpp is now the default local AI runtime for new installs:** the desktop setup wizard downloads the `llama-server` runtime (~18 MB) plus a GGUF vision or text model, configures the app, and starts the daemon automatically — no manual setup. If Ollama is already installed, it's detected and reused and you're never asked to install llama.cpp too. Both runtimes stay supported.
- **GGUF model selection in the wizard:** GPU machines are recommended a 7B vision model (Qwen2-VL 7B Q4_K_M + mmproj), CPU machines a lighter 2B vision model, and document/audio workflows a compact text model (Qwen2.5-3B). Verified HuggingFace download URLs with an `hf-mirror.com` fallback.
- **In-app engine switch boots llama.cpp:** switching the engine radio to "Local (llama.cpp)" starts the server if it was installed but idle.

### Code Quality
- **21 new tests** (GGUF catalog, model recommendations, runtime URL resolution, config wiring, wizard plan runtime-awareness, server lifecycle, OpenAI-compatible text/override paths); 290 total, all passing. Ruff clean (pre-existing baseline only).

---

## [v1.6.1] — 2026-08-08

### Fixed
- **Honest model status:** `OllamaProvider.available_models()` no longer falls back to the config catalog, so models can't show as "(installed)" while the Ollama daemon is down. Download buttons now appear for every model that isn't actually installed (reported in v1.6.0 first-run).
- **Wizard buttons always reachable:** the use-case questionnaire and the one-time download plan dialogs are now resizable with a screen-clamped height and a scrollable list, so the Continue/Cancel (and Start setup/Back) buttons can never be pushed off-screen. Enter/Escape keys work.
- **In-app dependency setup:** when FFmpeg/ExifTool are missing or the local runtime is down, the app now surfaces a "Setup incomplete — open setup wizard" button that re-runs `bootstrap --setup`, instead of leaving you with red badges and no way forward.
- **No Streamlit chrome flash:** `[client] toolbarMode = "minimal"` in `.streamlit/config.toml` stops the Run/Deploy toolbar from flashing before the CSS injection strips it.

### New
- **llama.cpp runtime fallback:** a local `llama-server` (OpenAI-compatible, `localhost:8080`) is auto-detected and appears as a "Local (llama.cpp)" engine option when Ollama is absent — vision and text analysis route through the same provider interface (`LlamaCppProvider`). Ollama remains the bundled default; llama.cpp is for users who run it. Override the endpoint with `LLAMACPP_BASE_URL` or `model.llamacpp.base_url`.

### Code Quality
- **7 new tests** (provider registry, llama.cpp provider + detection); 269 total, all passing. Ruff clean (29 pre-existing baseline).

---

## [v1.6.0] — 2026-08-02

### New Features
- **Marketing-focused README:** Rewrote `README.md` as a user-first pitch — problem framing, benefit-led copy, screenshots, who-it's-for, and roadmap. Added a branded header banner (`assets/header.png` + `assets/header.svg`) and UI previews (`assets/screenshot-staging.png`, `assets/screenshot-dashboard.png`, `assets/screenshot-wizard.png`). Technical depth now lives in `README_TECH.md`.
- **First-run onboarding wizard:** Use-case questionnaire (videos / photos / documents / spreadsheets / audio) → dependency + model install plan → Ollama registry-validated model picker. Profile persists to `%APPDATA%\ai-media-renamer\setup.json`. "Skip" launches the app without installing. `--setup` re-runs the wizard.
- **In-app model download:** sidebar dropdowns list all catalog models with `(installed)` / `(not installed)` markers and per-model download buttons with live progress; Configuration tab "Setup & onboarding" re-launches the wizard.
- **Separate text model for documents & audio:** `config.model.text_model` (default `qwen2.5:3b`); document/audio prompts no longer go through the big vision model. Sidebar text-model selector (non-vision models only, download button). `check_environment()` reports `text_models` / `text_model_available`.
- **Audio file upload & analysis:** Audio files (MP3, WAV, FLAC, AAC, OGG, M4A, WMA, OPUS, AIFF, ALAC, APE, WV) can now be uploaded and analyzed. Transcription fed into AI analysis context. New `audio_naming` prompt profile.
- **Audio fingerprint duplicate detection:** Chromaprint-based audio fingerprinting detects files with same audio but different visuals. Cross-modal detection: video vs video (pHash), audio vs audio (Chromaprint), and mixed-type isolation (SHA-256).
- **CLI document & audio support:** CLI now processes documents (text extraction) and audio files (transcription) alongside video and images. `valid_exts` includes all 4 media types.
- **Audio metadata writing:** ExifTool metadata for audio files — ID3 tags for MP3/AIFF/APE, XMP for WAV/FLAC/OGG/WV, QuickTime atoms for M4A/AAC.

### Improvements
- **Wizard UX:** modern dark theme (accent `#4f8cff`), row-click checkbox toggles, Select all / Clear, honest model-size ranges ("1.8–6.0 GB" / "1.0–4.7 GB"), scrollable resizable model dialog with pinned header/footer, themed progressbar.
- **No more wizard freeze:** registry checks go through a queue drained by a main-thread poll; dialogs close via `_close_dialog()`; `main()` uses `_show_modal()` (update loop) instead of `wait_window()`. Closing mid-registry-check returns <0.5s.
- **Extension management:** Audio extensions configurable in Configuration tab (4th column). Default list in config.json/config.default.json.
- **Staging table:** Type column now shows "audio", "doc", or "media" with file extension. Audio files show transcription snippet in summary column.
- **Duplicate detection expanded:** `find_duplicates()` now handles 3 hash types: pHash (visual), SHA-256 (document), Chromaprint (audio). `_chromaprint_similarity()` computes pairwise audio fingerprint similarity (0.85 threshold).
- **GPU→CPU fallback:** video frame extraction retries with software decoding when hardware decode fails; app shows a durable "GPU decoding failed … fell back to CPU" warning.

### Code Quality
- **13 new tests:** Audio build_commit_args, chromaprint similarity, duplicate detection with audio fingerprints. 220 total tests, all passing.
- **README simplified:** Features, CLI details, and "Why Use This?" moved to README_TECH.md. README.md is now a concise landing page.

---

## [v1.5.0] — 2026-07-27

### New Features
- **Undo/rollback engine (18.1):** `log_commit_batch()`, `rollback_last_batch()`, `list_undo_batches()` in engine.py. CLI `--rollback` flag. "Undo Last Commit" button in Analytics tab. All commit paths log undo records.
- **Pydantic structured outputs (18.2):** `AssetAnalysisResponse` model validates AI responses. OpenAI/Groq/OpenRouter use `response_format` for structured output. Fallback chain: Pydantic → raw JSON → error.
- **ExifTool batching (18.3):** `_build_commit_args()` helper, `execute_commit_batch()` for single-IPC batch writes, `execute_batch()` on ExifToolSession. Reduces metadata write overhead from ~200ms × N to ~200ms total.
- **Audio transcription (19.1-19.3):** `faster-whisper` integration for local audio transcription. `extract_audio_from_video()` via FFmpeg. Phase 1 extracts+transcribes audio for all video files. Transcription fed into AI prompt context.
- **Per-format document metadata (16.3):** DOCX metadata via python-docx, XLSX via openpyxl. TXT/MD/RTF/CSV/PPTX skip metadata with no error. `skip_metadata` param on `execute_commit()`.
- **Model selection wizard (17.1-17.3):** tkinter dialog with 4 model options (Qwen2.5-VL 7B recommended, 3B, Qwen3-VL 4B, Moondream 2). Bootstrap downloads user-chosen model. Vision model detection returns installed model list.

### Removed
- **All PostHog telemetry:** the opt-in analytics system introduced in v1.4.0 was removed in full — `track_event()`, the PostHog SDK, `TELEMETRY_FILE`, and the opt-in dialog/toggle no longer exist. The app collects no usage data. PRIVACY.md documents "no telemetry". (v1.4.0 changelog entries below describe the system as it existed at that release.)

### Improvements
- **Document categorization fix (16.1):** `get_active_prompt()` now appends explicit IMPORTANT constraint listing only profile-specific categories. Multiple needle replacement patterns for robustness.
- **Document duplicate detection (16.2):** `compute_asset_hash()` returns `sha256:{hash}` for documents (text content for small text files, raw bytes for binary). `find_duplicates()` groups by hash type, compares within groups only.
- **FontBBox suppression (16.4):** pdfminer.six warning suppressed in `extract_text_pdf()`.
- **Vision model detection fixed:** Added `qwen2.5-vl` and `qwen3-vl` prefixes to `VISION_MODEL_PREFIXES`. Fixes "no vision model installed" false negative when Ollama returns hyphenated model names.

### Code Quality
- **Pydantic:** `pydantic>=2.0.0` added to requirements.txt. `AssetAnalysisResponse` BaseModel with validation.
- **faster-whisper:** `faster-whisper>=1.0.0` added to requirements.txt. Lazy-loaded model cache.
- **Test count:** 176 tests passing (up from 158).

## [v1.4.0] — 2026-07-25

### New Features
- **Duplicate detection (13.1):** `compute_asset_hash()` uses FFmpeg + imagehash to generate perceptual hashes. `find_duplicates()` compares all staged assets with configurable threshold. UI button flags near-identical assets before commit.
- **User ratings (13.2):** Thumbs up/down column in staging table. Ratings sync to session state, logged to JSONL, and tracked in PostHog (if opted in).
- **Session persistence:** `save_session()`, `load_session()`, `list_sessions()` in engine.py. Sessions saved to `%APPDATA%/ai-media-renamer/sessions/`. Resume analysis across app restarts.
- **Config reset mechanism (3 levels):** Auto-recovery from `config.default.json` on corruption. `--reset-config` CLI flag. "Restore Default Configuration" button in Configuration tab.
- **Config editor tab:** Edit AI models, categories, extensions, and prompt profiles directly in the web UI.
- **Category management:** Add, remove, and rename categories in-app. Changes persist to config.json.
- **Extension management:** Add custom video/image file extensions in the Configuration tab.
- **Telemetry system (opt-in):** PostHog integration for anonymous usage analytics. First-launch opt-in dialog. Toggle in Configuration tab. Privacy policy in PRIVACY.md.

### Improvements
- **Commit beep:** Whoosh WAV sound replaces sine tone. Plays via hidden `<audio>` element (no visible player UI).
- **Sidebar cleanup:** Redundant delete button removed. Model wipe consolidated in Configuration tab.
- **CLI batch size warnings:** Warns when processing very large directories.
- **CLI advanced features expander:** Donation links and advanced options in CLI mode.
- **PRD checkbox sync:** Lines 114-116 marked complete (config editor, category mgmt, extension mgmt).
- **PostHog host comment:** Clarifying comment added to `POSTHOG_HOST` constant.

### Code Quality
- **Type hints:** All 118 functions across engine.py, app.py, and cli.py annotated with return types and parameter types.
- **Docstrings:** Google-style docstrings added to ~84 functions that lacked them.
- **mypy configuration:** `pyproject.toml` updated with `[tool.mypy]` section and third-party overrides.
- **Test infrastructure:** pytest-cov added, `tests/conftest.py` with shared fixtures.
- **New test files:** test_config_extended.py (12), test_session.py (7), test_duplicate_detection.py (5), test_telemetry.py (10), test_cli_helpers.py (8) — 42 new tests.
- **Total test count:** 158 tests passing (up from 116).
- **Coverage baseline:** 60% on engine.py.

### Bug Fixes
- **F821 Image import:** Added missing `from PIL import Image` in `_compute_image_hash()`.
- **CLI return in main:** Fixed bare `return` → `sys.exit(0)` in `if __name__ == "__main__"` block.
- **config.default.json:** Created factory-default config bundled in EXE for auto-recovery.
- **load_config default path:** `default_path` now derived from `full_path.parent` (not `script_dir`), preventing accidental config file discovery.

---

## [EXE Delivery] — 2026-07-12
- **PyInstaller build pipeline:** `build.spec` with `console=False`, `hooks/hook-ollama.py`, bundles app + deps into `AIMediaRenamer.exe`
- **Bootstrap launcher (`bootstrap.py`):** Dark tkinter GUI with 6-step setup — checks for ExifTool, FFmpeg, Ollama, and the AI vision model; auto-downloads and installs any missing dependencies silently. Progress bars with download speed/ETA. Runs Streamlit as a hidden background process (`DETACHED_PROCESS | CREATE_NO_WINDOW`). Exits completely on launch — no tray icon, no lingering process.
- **First-run port check:** Detects if Streamlit is already running on `localhost:8501` → opens browser without launching a second instance.
- **Streamlit branding hidden:** CSS injection removes Streamlit hamburger menu, deploy button, footer, header, toolbar, and status widget from the app. Config set to `headless=true`, `gatherUsageStats=false`.
- **Update checker (`engine.py`):** `check_for_updates()` hits GitHub API to compare `VERSION` against latest release tag. Used in both bootstrap (step 5 with [Download Update] button) and in-app sidebar ("🔍 Check for Updates" button).
- **`VERSION` constant (`engine.py`):** `"v1.2.0"` — single source of truth for update comparisons.
- **Auto-download helpers (`engine.py`):** `download_file()` streams with progress callbacks, `wait_for_ollama_service()` polls localhost:11434 until ready.
- **Icon:** Placeholder `icon.ico` generated via PIL (blue gradient + play triangle + pencil overlay, 16-256px sizes).
- **CI/CD:** `.github/workflows/build.yml` — builds EXE on `v*` tag push, uploads to GitHub Release.
- **Docs:** README.md and README_TECH.md updated with "Download the EXE" / "Building from Source" sections.
- `.opencode/plans/phase-r-multi-provider.md` deleted (Phase R complete).

## [CLI Phase 1-5] — 2026-07-12
- **CLI: `--case-style` / `--style` flag** — Choose from `snake_case`, `camelCase`, `kebab-case`, `pascal_case`, `lowercase`. Replaces the hardcoded `snake_case`.
- **CLI: `--max-chars` / `--max` flag** — Set max filename length (0 = no limit).
- **CLI: `--force` flag** — Re-analyze all files, skipping the `is_already_processed()` check.
- **CLI: `--export-csv <file>`** — Export staging data to CSV after AI analysis.
- **CLI: `--import-csv <file>`** — Skip extraction + analysis entirely; load staging from CSV.
- **CLI: `--dry-run`** — Preview all file operations without modifying anything.
- **CLI: Interactive mode enhanced** — Per-asset options: `[A]ccept`, `[S]kip`, `[R]e-analyze` (cached frame, no re-extraction), `[E]dit name`, `[B]ulk-apply category` to remaining assets.
- **CLI: Restructured into helper functions** — `_run_staging_phase()`, `_commit_all()`, `_interactive_commit()`, `_preview_dry_run()` extracted for clarity.
- **`is_already_processed()` bug fix** — Changed from `-s3` raw output (catches ExifTool errors/warnings as false positives) to `-json` structured parsing. Only returns True when the specific `XMP-dc:Description` key exists in the JSON output.
- **config.json religious_landmarks prompt expanded** — Added 30+ specific landmarks (Masjid al-Aqsa vs Dome of the Rock distinguished, Ghawth al-A'zam Baghdad, Aala Hazrat Bareilly, Imam Ali Najaf, Imam Hussein Karbala, Al-Askari Samarra, Fatima Masumeh Qom, Shah Cheragh Shiraz, Nasir al-Mulk, Hagia Sophia, Suleymaniye, Al-Azhar, Muhammad Ali, Sultan Hassan, Kairouan, Djenne, Umayyad, Al-Nuri, Sultan Qaboos, Putra Mosque, Istiqlal, and more). Added Islamic art/geometry/architecture reference section.
- **config.json general_balanced prompt updated** — Landmark identification rule added. Grid instructions removed from all 5 non-custom profiles (single-frame extraction).

## [Layer 3 Complete] — 2026-07-12
- **Staging search/filter:** `st.text_input` above the data editor filters by name, category, or tags with instant matching. "Showing N of M" caption.
- **Bulk category assignment:** Select-all checkbox + dropdown apply to checked rows. Custom category entry via "custom" option with inline text input.
- **Column sorting:** Removed redundant sort dropdown — Streamlit's `st.data_editor` provides native click-to-sort column headers.
- **CSV export/import:** `export_staging_csv()` / `import_staging_csv()` in engine.py. "Export Staged Changes" button and import expander.
- **Single-frame extraction:** `process_video_to_base64()` now extracts one frame at the video midpoint instead of a 5×2 storyboard grid. Eliminates "series of frames" / "grid of" descriptions in AI summaries. Previews show a single frame.
- **AI Prompt Profile moved to main interface:** Removed from sidebar, placed right before the "Run AI Analysis" button — changeable per analysis run.
- **Custom categories in data editor:** SelectboxColumn options dynamically include all categories found in staged assets (including previously applied custom ones).
- **Pre-analysis Advanced Features expander removed:** Case style, max chars, and naming pattern controls consolidated into the staging "Naming Settings" expander with live preview updates.
- **Re-analyze UX simplified:** Replaced per-asset row buttons + "Re-analyze All" with a single "Re-analyze Selected" button below the table. Filters `base64_cache` to checked rows and restarts Phase 2.
- **Export JSON removed:** Only "Export Staged Changes" (CSV) remains.
- **Commit cleanup:** Clears `uploaded_files`, `base64_cache`, `staged_assets`, `temp_dir`, and `analysis_done` so re-analysis works without re-upload.
- **Blank category display fixed:** `asset.get("suggested_category") or "uncategorized"` handles empty strings properly.
- **Vision model warning on first render:** Uses `cur_val` instead of `st.session_state.get(model_key, "")`, fixing the false warning on default model selection.
- **Extraction status visibility:** `st.success("✅ Step 1 complete: N files extracted")` displayed at start of Phase 2 so progress doesn't appear empty during analysis.
- **Apply button alignment:** Caption + collapsed selectbox + button in 3-column layout for proper alignment.

## [Bugfix batch 1] — 2026-07-12
- **VISION_MODEL_PREFIXES narrowed:** `"qwen2"` matched `qwen2.5-coder` (non-vision). Changed to `"qwen2.5vl"` and `"qwen2-vl"`.
- **Model dropdown shows all models:** Removed vision filter from `available_models()` so all installed Ollama models appear in the dropdown.
- **Non-vision model warning:** Sidebar now shows `⚠️ This model may not support vision analysis.` when a non-vision model is selected.
- **Duplicate emoji fixed:** Upload warning no longer renders `⚠️` twice (`icon` param vs message text).
- **Profile selector widget conflict:** Removed `index` param; uses session state init instead.
- **config.json prompts fixed:** 3 profiles (`general_broll`, `cinematography`, `motion_overlays`) stored as JSON arrays instead of strings — `get_active_prompt().replace()` would crash on those profiles. Converted to single strings.

## [Milestone 4.2] — 2026-07-11
- **Planning & Documentation overhaul:**
  - `prd.md` expanded with ~20 new feature checkboxes: prompt profiles, multi-provider AI, case styling, duplicate detection, Advanced Features expander, subdirectory CLI flag, config editor, naming templates, and more
  - `implementation_plan.md` grew from 53 to ~80 tasks across 12 layers (new Layer 12: Duplicate Detection & Feedback)
  - `audit.md` updated with 3 new bugs: static images→motion_graphics, grid description bleed, HW accel AMD AMF gap
  - `task.md` reset to point at Phase O (QoL Polish): footer, jargon removal, dismissible summary, HW accel fix
  - Out-of-scope section updated: removed items now in-scope, added new out-of-scope items (AI content detection, audio analysis, desktop app bundling)

## [Milestone 4.1] — 2026-07-11
- **Per-asset rerun loop:** Phase 2 now processes one AI call per `st.rerun()` — eliminated browser disconnection on large batches. Phase 1 (parallel extraction) still runs once.
- **Metadata fixes for Windows:**
  - `XMP-dc:Subject` split into individual `-XMP-dc:Subject=tag` args per tag (prevents Windows reading comma-separated string as a single literal tag)
  - Added `-EXIF:XPKeywords=tag_string` for images (Windows Explorer reads this for the "Tags" column in Properties)
- **Clear All button:** Dynamic `key=f"fu_{clear_counter}"` on file uploader so it forgets files when cleared. Counter incremented in the Clear All handler.
- **Output directory default:** Changed from `"."` (project root) to `~/Desktop/RenamedMedia`. Removed editable output_dir widget to prevent caching conflicts.
- **Source directory input removed:** The separate "Local folder path" text input and scanner logic eliminated. File uploader is now the sole input method.
- **Commit message persistence:** Commit result stored in `st.session_state.commit_message` so it survives reruns. Inline `st.success()`/`st.warning()` removed to prevent double messages.
- **Persistent commit message:** Simplified condition from `and not analysis_done and not analysis_in_progress` to bare `if commit_message:`.
- **`st.text_input` widget caching fix:** Dynamic `key` parameter forces widget to re-read `value` when source context changes — prevents stale output_dir display.
- **Context documentation files:**
  - Added `AGENTS.md`, `prd.md`, `implementation_plan.md`, `audit.md`, `task.md`
  - Updated `PROJECT.md`, `README.md`, `CHANGELOG.md`

## [Milestone 4.0] — 2026-07-11
- **Web application:** New `app.py` using Streamlit with 2 tabs — Upload & Analyze (with inline staging matrix) and Analytics Dashboard.
- **Module split:** Core engine extracted to `engine.py`. CLI workflow moved to `cli.py`.
- **Extended AI prompt:** Full cinematography analysis instructions (shot types, camera movement, lighting, color, composition, mood).
- **Cinematography config:** Reference tables for shot types, camera moves, lighting, color palettes, composition, moods.
- **Editable staging table:** `st.data_editor` with dropdown category, editable filename, editable tags, checkbox selection.
- **Live analytics dashboard:** Auto-refreshing stats cards, Plotly charts, filterable event timeline.
- **File upload workflow:** Upload via Streamlit, save to temp dir, parallel extraction + sequential AI analysis.

## [Milestone 3.3] — 2026-07-11
- **External configuration:** All constants moved from hardcoded globals into `config.json`.
- **Expanded categories:** Category taxonomy grew from 12 to 38 entries.
- **Custom category override:** Uncategorized assets prompt user to assign a custom category.
- **File logging:** JSON Lines logging to `logs/renamer_YYYY-MM-DD.jsonl`.
- **CLI & UX:** Cleaner startup with config validation.

## [Milestone 3.2] — 2026-07-11
- **Category validation:** AI `suggested_category` validated against allowed taxonomy; invalid values fall back to `uncategorized`.
- **Image preview downscaling:** Hi-res images downscaled in memory via FFmpeg (1024px max edge).
- **Structured AI error handling:** Typed error results with actionable messages; `--verbose` debug flag; one automatic retry on transient failures.
- **Parallel metadata commits:** `ThreadPoolExecutor` with one `ExifToolSession` per worker thread.
- **Documentation:** README, PROJECT.md, requirements.txt.

## [Milestone 3.1] — 2026-07-08
- Fixed hi-res image analysis error — num_ctx increased from 4096 to 8192.

## [Milestone 3] — 2026-07-08
- High-performance memory-based processing.
- Persistent ExifTool background processes.
- Automated hardware acceleration with CPU fallback.
