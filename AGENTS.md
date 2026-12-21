# AGENTS.md — Master Configuration & Session Orchestrator

This is the root instruction file. Every session MUST read this first, then delegate to the specialized context files listed below.

---

## Mandatory Context File Check Order

Before any code generation, read ALL of the following files in this exact order:

1. **@AGENTS.md** — Master rules: module boundaries, naming conventions, Windows constraints, and session workflow. Every line of generated code MUST comply.
2. **@prd.md** — Absolute scope boundary. Never implement anything outside this document. Never strip features the PRD guarantees.
3. **@implementation_plan.md** — The full milestone backlog. Mark tasks with `[x]` as they are completed. Never skip phases or reorder them. (Today this file is a historical v1/v2 record — see its banner; only follow it if a current plan has replaced it.)
4. **@task.md** — Active session scratchpad. Read this for immediate micro-tasks. Update it before finishing every session.
5. **@audit.md** — Known bugs, orphaned code, and PRD divergences. Must be consulted before marking ANY task as complete.
6. **@DESIGN.md** — UI-only work: before building/changing frontend UI, read it (local motion/robustness/performance rules distilled from the vendored skills in `.opencode/skills/`). It ranks **below** `@prd.md` and this file; skip it for backend-only sessions.

---

## Session Workflow

### 1. Start
```
Read @AGENTS.md → Read @prd.md → Read @implementation_plan.md → Read @task.md → Read @audit.md
```

### 2. Execute
- Pick the next item from `@task.md` (or `docs/HANDOVER.md`). Use `@implementation_plan.md` checkboxes only when a current plan has replaced the historical one.
- Generate code that strictly follows the rules in this file (`@AGENTS.md`).
- Never exceed the scope defined in `@prd.md`.

### 3. Verify (before marking done)
- Cross-check new code against every item in **@audit.md** Section 1 (bugs) and Section 3 (divergences).
- If the new code introduces a bug, creates orphaned code, or diverges from `@prd.md`, fix it before proceeding.
- If the new code resolves an existing audit item, update `@audit.md` with a resolution note.

### 4. Commit
- Update `@task.md`: clear completed items, verify `@implementation_plan.md` checkbox, sync `@audit.md` if applicable.
- Leave the session with `@task.md` pointing at the next unstarted micro-task.

---

## Critical Technical Quick Reference

### Commands
```bash
pip install -r requirements.txt
python launch.py                  # web app (primary: FastAPI + React SPA)
python cli.py "path/to/dir"       # CLI
python cli.py "path/to/dir" --verbose --profile cinematography --case-style kebab-case --max-chars 60
python cli.py "path/to/dir" --dry-run                              # preview only
python cli.py "path/to/dir" --force                                 # re-analyze all
python cli.py "path/to/dir" --export-csv staging.csv                # export after analysis
python cli.py "path/to/dir" --import-csv staging.csv                # skip analysis, load from CSV
ruff check .                      # lint
pytest                            # unit tests
# Desktop (Tauri v2 shell)
npm run tauri dev                 # Vite HMR + backend on 8000 (run `npm run dev:backend` first)
npm run dev:backend               # windowed backend on 127.0.0.1:8000 (no launch)
pwsh scripts/build-desktop.ps1    # supported release build: SPA, PyInstaller backend, NSIS installer + updater artifacts
npm run tauri build               # packaging only — can ship a stale UI if the SPA/backend were not just rebuilt
pwsh scripts/dev-all.ps1          # start llama-server + backend + Vite with one command
python scripts/check_versions.py --tag v2.2.7   # version consistency gate (use the current release tag)
pwsh scripts/cargo-test-gnu.ps1                # Rust tests on the local MinGW toolchain
```

### Local AI runtime — llama.cpp only
- In-app setup (`/api/setup/*` → `bootstrap.run_setup_flow`) installs `llama-server.exe` (~18 MB) + a GGUF vision/text model for fresh installs (`LLAMACPP_GGUF_CATALOG`, `configure_llamacpp_install`, `ensure_llamacpp_server`). llama.cpp is the only supported local runtime. Downloads resume via Range requests from the `.part` file. **Never** push a multi-GB download at someone who already has models: the model step first reuses the saved model (`_configured_model_ready`), then any usable launcher profile (`_existing_local_model` → `find_local_models`, capability-matched, only when its own `llama-server` is present so foreign flags cannot reach the bundled runtime), and `skip_models=True` (`setup.skip_models`) skips the catalog download entirely — in that last case the server step is skipped too (`models_pending`) instead of failing, and the user picks a model on the Models page.
- `llama-server` speaks OpenAI-compatible API on `http://127.0.0.1:8080/v1`; `LlamaCppProvider` uses it. Text-only analysis (documents/audio) goes through `OpenAIProvider._analyze_prompt_only()` with the text model.
- Runtime chosen at setup time persists in the setup profile (`runtime` field: `""`, `"llamacpp"`). Setup runs in a standalone minimal Tauri window (`/setup` route outside the app shell, frameless); cancelling is cooperative and never stops the backend. Backend startup failures show the in-app startup-error page, not a native dialog.
- The backend warms the local server at startup via `server.main.start_llamacpp_in_background()` when a GGUF exists and the base URL is loopback. It never blocks startup and `shutdown` only stops a process this backend spawned (`_llamacpp_proc`), so an externally started server survives a backend restart.
- A model you supply yourself is configured by `configure_llamacpp_custom()` (Models page → `POST /api/models/activate`): `model.llamacpp` may also carry `vision`, `ctx`, `extra_args` and `server_exe`. `ensure_llamacpp_server()` honours them; `restart_llamacpp_server()` restarts only an app-owned process, and the route restores the previous `model` section when the new one fails to load.
- **One-click model picker:** `discover_llamacpp_launchers()` parses `.bat`/`.cmd`/`.ps1`/`.sh` llama.cpp launchers (`parse_llamacpp_launcher()`: encoding by BOM (UTF-8/UTF-16), `^`/backtick/`\` continuations, `set VAR=`/`export VAR=`/`$env:VAR =` assignments, `%VAR%`/`$VAR`/`$env:VAR`/`${VAR:-default}` substitution, `$PSScriptRoot`/`Join-Path`, `&`/`call`/`start`/`exec` prefixes, `--flag=value` inline values, quoted paths with spaces, drops `-m`/`--mmproj`/`--alias`/`-c`/`--host`/`--port`, keeps the rest as `extra_args`, forces loopback). `find_llamacpp_server()` locates a `llama-server` (configured → PATH → install dirs); `find_local_models()` lists what can be used without downloading (saved model first, then usable launcher profiles; `fit` attached). `GET /api/models/installed` returns models (with `fit` from `estimate_model_fit()` + `hardware_info()`), `profiles`, `llamacpp` and `hardware`. The Models page groups profiles by `model_path` with a variant selector and offers a per-activation vision override; Settings edits `model_dir`/`scan_dirs` (the `PUT /api/config` route rejects a non-existent folder, validating only the patched keys).
- **Fit estimate:** `estimate_model_fit()` reads the GGUF header through `engine_gguf.py` (bounded metadata read, never the tensor data) for layers, KV heads, key/value length, architecture and expert counts, computes the KV cache for the context (honouring `-ctk`/`-ctv` quantized cache from `extra_args`), and falls back to the old size heuristic when the file cannot be read. Advisory only - it never blocks a load. `_speed_hint()` is calibrated against measured runs and shown in the UI as "Estimated ..." with a tooltip saying a faster GPU finishes sooner: on 2026-12-18/19 a 21.7 GB 35B MoE vision profile averaged 152 s per asset over 24 real files (51-384 s) on the RTX 5060 laptop, so `mixed` is a mean (7.0 s/GB) with the measured spread (2.4-17.7); `gpu` 2.5 rests on one 22.5 s document run and `cpu` 8.0 is uncalibrated. Do not change the factors without new measurements.
- **Activation is a background job** (`_run_activation` thread; `POST /api/models/activate` returns immediately, poll `GET /api/models/activate-status` → `running`/`done`/`error`). Do not make the POST block again: a 20 GB model can take minutes to load.
- **Reasoning models:** Qwen3.x can answer 200 with empty `content` (tokens spent in `reasoning_content`). `OpenAIProvider._ensure_visible_content()` retries once with `chat_template_kwargs={"enable_thinking": False}` and raises a clear error if nothing is visible; `analyze()`/`_analyze_prompt_only()` fall back to `reasoning_content`.
- **Malformed answers:** `_analyze_messages()` is the single complete→validate path; a `json_parse_error`/`missing_keys` answer is repaired once by resending the bad reply with a short "return only the JSON" instruction (the image is never resent). The per-request timeout comes from the facade (`model.llamacpp.request_timeout_s`, default 900 s) - leaf modules must not import `engine` to read config.
- If this backend spawned the server, a watchdog (`llamacpp_watchdog_tick()`, 15 s interval) restarts it if it dies mid-session. Foreign servers are never watched or stopped. The same watchdog stops an owned server after `model.llamacpp.idle_unload_seconds` (default 600; 0 disables) with no analysis or activation, so a model left loaded in the tray does not hold VRAM/RAM for hours; `deps.note_llm_activity()` resets the clock and `run_analysis`/the model test route load the server again on demand (`deps.llm_hibernated()` keeps the watchdog from reloading it right away).

### Auth & desktop boundaries
- With `AMR_AUTH_ENABLED=1`, **all** `/api/*` routes use `deps.require_auth` (reads included); `/health` and `/api/auth/token` stay public. Desktop mode is gated separately by the shell's bearer token in `server/main.py`.
- Tauri v2 is deny-by-default: every command in `src-tauri/src/lib.rs::generate_handler!` must also be granted in `src-tauri/permissions/desktop.toml` and referenced by both capability files. `tests/test_desktop_permissions.py` enforces this.
- Browser mode cannot expose real filesystem paths from drag-and-drop; the folder browser (`DirectoryPicker`) is the supported browser path. Native drag-drop and pickers are desktop-only.

### Module roles
| File | Role | Must never |
|---|---|---|
| `engine.py` | Pure importable core | Call UI, run as entrypoint |
| `launch.py` | Desktop entrypoint (spawns uvicorn, opens browser) | Reimplement engine logic |
| `server/` | FastAPI backend + WebSocket analysis streaming | Reimplement engine logic |
| `frontend/` | React (Vite + TS) SPA | Talk to the engine directly |
| `cli.py` | CLI entrypoint | Reimplement engine logic |
| `config.json` | Single source of truth | Duplicate config in Python code |

### Per-asset analysis loop (server/routes/analysis.py - most commonly broken pattern)
- Phase 1 (parallel FFmpeg extraction) runs ONCE per session.
- Phase 2 streams ONE `analyze_asset_with_ai()` result per asset over the WebSocket, advancing an index; never batch AI calls in one blocking pass.
- A failed AI call is retried ONCE (0.5 s pause) before `asset_error` is emitted; extraction is never repeated, `vision_not_supported`/`api_key_missing` are not retried, and a pending cancel request suppresses the retry.
- Exact duplicates in one run are grouped first (`exact_duplicate_groups`: size → head/tail sample → full SHA-256): the leader is analyzed once and each member is staged from its row with a `_dupN` suffix and a review reason, never a second AI call. An interrupted batch is resumable: `deps.RUN_JOURNAL_FILE` holds the inputs (written once) and `deps.RUN_JOURNAL_STATE_FILE` the processed count and status (a ~78-byte atomic rewrite per asset, so a 100k-file run writes megabytes, not terabytes), and retained staging previews are capped (`STAGING_PREVIEW_CAP`) so a huge batch stays bounded - do not re-add unbounded per-row previews or per-asset full-journal rewrites.
- A staged row may carry `review_reasons` (colour that disagrees with the frame, an almost empty frame, a duplicate); the UI shows them as a Review badge, never a modal.
- Re-analysis: filters `base64_cache` to selected file names and restarts the same Phase 2 loop.

### Single-frame extraction (engine.py)
- `process_video_to_base64()` returns ONE frame (the most detailed sample, `_best_frame_offset()`), while analysis sends `preview.video_frames` frames (clamped 1-5; unset or 0 = Auto from VRAM/RAM via `suggested_video_frames()`, set in Settings) from `_video_frame_offsets()`: the duration is split into N windows and each window's most detailed frame goes as its own image part. The provider falls back to frame 0 when the server rejects multiple images; images, documents and audio are unchanged.
- AI receives two representative frames per video by default (separate image parts, never a grid) - grid descriptions in summaries were the reason the storyboard was removed, so never send a composed grid.
- `-ss` before `-i` (input seeking) for speed; `-vframes 1`; scale via `VIDEO_GRID_SCALE`.
- Images: downscaled via FFmpeg to `IMAGE_PREVIEW_MAX_EDGE` (1024px) in memory.

### Text extraction (engine.py)
- TXT/MD/RTF go through `extract_text_plain()`: UTF-8 first, then cp1252 so legacy punctuation survives; newlines are normalised.
- RTF is cleaned by `_strip_rtf_control_words()` before analysis — destination groups (font/colour tables, pictures) are dropped, `\'hh`/`\uN?` escapes decoded, `\par`/`\tab` mapped.
- `server/routes/analysis.py::_classify()` delegates to `engine.asset_kind()`; do not reintroduce a second extension list there.

### ExifTool metadata (engine.py — most commonly misconfigured)
- `XMP-dc:Subject=` — one arg PER TAG. Never comma-separated.
- `EXIF:XPKeywords=` — images only (Windows "Tags" column).
- Metadata IS correct (verified by DaVinci Resolve, Premiere Pro). Windows Explorer just doesn't surface XMP for MP4 — not a bug.

### Session state (v2 backend)
- The "current" staging set lives in `server/deps.py` as module-level `ACTIVE_STAGING` (`get_active_staging()` / `set_active_staging()`), not in a UI framework's session dict.
- Cancellation is a single shared `threading.Event` (`get_cancel_event()` / `reset_cancel_event()`); one analysis job runs at a time.
- Client-side state (selected files, staging rows) is React state in `frontend/src/pages/`. The server keeps only the in-memory staging set; saving a session (Sessions page) explicitly writes it to a session file.
- Global shortcuts live in `App.tsx` (Ctrl/Cmd+Enter runs analysis on `/analysis` only, Ctrl/Cmd+S saves a session, Delete removes selected staging rows, Escape dismisses transient UI). **Never intercept Ctrl/Cmd+Z in editable fields** — native text undo must win there. On Staging (non-editable focus only) Ctrl/Cmd+Z dispatches `amr:undo-delete` and restores the last deleted batch at captured indexes; keep-alive hidden pages must not respond to run/delete shortcuts (path guards already handle this).

### AI profile selection & auto-routing
- Selected in `frontend/src/pages/Analysis.tsx` (`profile` state, options from `config.prompt_profiles`) and sent per run in the WS payload.
- Server calls `engine.set_active_profile(profile)` in `server/routes/analysis.py` before analyzing (this persists `prompt_profiles.active`).
- **Auto-routing** (`prompt_profiles.auto_route`, default `true`): text assets override the selected profile by type via `engine.resolve_profile_for_path()` — `document` → `document_naming`, `spreadsheet` → `spreadsheet_naming`, `audio` → `audio_naming`; video/image keep the selected profile.
- Per-asset switching MUST use `engine.profile_scope(name)` (context manager, in-memory only, restores on exit) — never `set_active_profile()`, which writes `config.json`. The routed name is emitted as `asset["profile"]`.
- CLI mirrors this in `cli.py` (`_analyze()` in `process_library`, and `_interactive_commit()`'s re-analyze branch).

### Staging categories
- `ALLOWED_CATEGORIES` (config `allowed_categories`, 54 entries) is the canonical set; `validate_category()` normalizes a name and falls back to `uncategorized` (flagging it invalid) when it is not in the active profile's list. Custom categories applied in bulk stay selectable because the UI unions them with the categories already present in the staged rows.
- Shared prompt rules live in ONE place: `FILENAME_STYLE_BLOCK` and `CATEGORY_HINT_BLOCK` in engine.py are appended by `get_active_prompt()` for media profiles only (`TEXT_ONLY_PROFILES` = document/spreadsheet/audio naming). Never copy such rules into the 9 profile prompts in config.json, and never embed an allowed-category list in profile text: the dynamic per-profile list is appended once (the old static list named only 40 of 54).
- Prompt rules are advisory; deterministic rules are enforced in code: `normalize_tags()` (lowercase, unique, max 8, no category words or filler), `strip_category_words()` on the staged name (guarded: never below 2 words, the row gets a review reason), and the per-run staged-name de-collision (`_2`, `_3` with a review reason). `prompt_fingerprint()` is logged at run start so an output can be traced to the prompt that produced it.
- `detect_dominant_colour()` buckets visible pixels into 12 hue buckets weighted by saturation x brightness and returns a colour only when the winning bucket holds more than half the weight (otherwise `None`); `dominant_colours()` reports every family above a 25% share (a gradient can be two colours). `colour_conflict()` never flags when ANY colour word in the name matches ANY detected colour. Cyan and blue are NOT a confident pair: real frames measured cyan at 172-204 degrees and blue at 214-221, so the boundary is ambiguous by nature. Do not go back to a plain circular mean hue: mixed red/warm frames averaged to "pink" in both directions on real assets.

### Windows constraints
- `str(fp).startswith()` for path checks (not `Path.startswith()` — positional on Windows).
- `Path.rename()` fails cross-drive — use `shutil.move()`.
- Long paths: pass `extended_path()` (the `\\?\` prefix, UNC-aware, idempotent, no-op below 240 chars) ONLY to the real move/copy/unlink calls in `engine_commit`/`engine_undo`; never to paths that are displayed, logged, compared or stored in staging rows/undo records.
- Probing arbitrary drives/folders must tolerate `OSError`: a disconnected mapped drive raises (e.g. WinError 55) instead of returning False, and `Path.exists()` propagates it on Python 3.12.
- macOS returns NFD filenames: `_path_key()` normalises to NFC on darwin only (`_is_macos()`), so do not normalise elsewhere.

---

## Verification Gate (MANDATORY)

Before marking ANY task `[x]` in `@implementation_plan.md`:

1. **Search** the new/changed files for any violation of `@AGENTS.md` rules:
   - Wrong naming convention?
   - Forbidden import?
   - Module boundary crossed (e.g., a `server`/`fastapi` import in `engine.py`)?
2. **Check** `@audit.md` Section 1 — did this introduce a new bug? Update the section if yes.
3. **Check** `@audit.md` Section 3 — did this diverge from `@prd.md`? If yes, revert the scope expansion.
4. **Update** `@task.md` — move completed items to done, add any discovered follow-ups.
5. **Final syntax check** — `python -m py_compile <file>` for every changed `.py` file.

Only after all five steps pass may a task be marked complete.

---

## Git Workflow

### 1. Feature branch first
- Before making any code modifications, create a new micro-focused feature branch from `main`.
- Branch naming: `feat/<short-description>` (e.g. `feat/upload-progress`, `feat/category-management`).
- Never commit or work directly on `main`.

### 2. Incremental commits
- After a task in `@task.md` is successfully implemented **and** passes the Verification Gate, make a local Git commit.
- Commit message format: `scope: concise description of what changed`
  - Examples: `upload: add progress bar during file copy`, `tests: add unit tests for config loading`
- Keep commits small and focused — one commit per completed task, not one giant commit for multiple tasks.

### 3. Push requires permission
- Do **not** run `git push` to the remote GitHub repository without explicit user approval.
- After committing, present the commit summary and ask before proceeding.
