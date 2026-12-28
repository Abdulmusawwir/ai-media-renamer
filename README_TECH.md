# AI Media Renamer — Technical Reference

Automatically organize, rename, and tag video, image, document, and audio assets using AI. 9 prompt profiles for different use cases. Comes with both a **CLI** and a **web app** (FastAPI backend + React SPA).

[![Tests](https://img.shields.io/github/actions/workflow/status/Abdulmusawwir/ai-media-renamer/tests.yml?branch=main&label=tests&style=flat-square)](https://github.com/Abdulmusawwir/ai-media-renamer/actions/workflows/tests.yml)

> This is the deep-dive reference: full feature list, CLI flags, config reference, module map, metadata tables, and system requirements.
>
> For the plain-language pitch, screenshots, and quick start, see [README.md](README.md).

### Download the desktop app

Pre-built installers are available on the [Releases page](https://github.com/Abdulmusawwir/ai-media-renamer/releases/latest). Current v2.2.7 builds ship as a signed, per-user NSIS installer (`AI Media Renamer_*_x64-setup.exe`) on a Tauri v2 shell; it bundles the Python backend and serves the built SPA locally. On first run the in-app setup (banner -> minimal window) checks FFmpeg, ExifTool and the llama.cpp runtime and downloads missing components (including `llama-server.exe` and a GGUF vision model) with resumable, checksum-verified downloads. If it finds a llama.cpp install with your own models (a launcher script or a model already saved in settings), it configures that instead and downloads no model at all; a checkbox on the first screen makes the choice explicit either way. The browser and CLI modes remain available from source.

### Building from Source

Node.js is required for the SPA (CI uses Node 24 for tests and Node 20 for the release build, so 20+ works) and Rust + Tauri v2 for the installer.

```bash
# Browser mode (FastAPI + React SPA)
pip install -r requirements.txt
python launch.py

# Desktop release - use this single command
npm run build:desktop
```

`npm run build:desktop` runs `scripts/build-desktop.ps1`: it removes any stale bundled backend, rebuilds the SPA and backend bundle, then builds the NSIS installer and checks both the installer and its signature. It also copies the installer to `dist\AI-Media-Renamer-<version>-setup.exe` (easy to find; the bundle copy lives in `src-tauri\target\release\bundle\nsis\`). Running `npm run tauri build` on its own can package an old UI and is not supported. Note the plain `ai-media-renamer.exe` in `src-tauri\target\release` is the app binary, not the installer — run the `*-setup.exe` to install.

### Other ways to run it

**Docker** — `docker compose up --build` builds the image (including the frontend) and serves the app on `http://127.0.0.1:8000`. The compose file mounts `./media` into the container at `/media` for the files you want to organize and persists app data in the `renamer_data` volume; its ports bind to loopback only by default.

**Windows quick launcher** — run `start.bat`: it installs Python via winget if missing, installs the package editable (`pip install -e .`), then runs `launch.py` on a free loopback port with the browser opened automatically.

**Manual dev servers** — run the backend with `uvicorn server.main:app --port 8000` and, in a second terminal, `cd frontend && npm install && npm run dev`. The Vite dev server proxies API calls to the backend (typically `http://localhost:5173`). For the full local stack in one command, use `scripts/dev-all.ps1` (see Quick Start below).

**LAN access (opt-in)** — the browser/source server binds to loopback unauthenticated by default. Set `AMR_AUTH_ENABLED=1` to require a bearer token on all `/api/*` routes (the frontend fetches one automatically from `/api/auth/token`), and `AMR_JWT_SECRET` to override the dev fallback secret; see the Security section below. The desktop shell always uses its own per-process token instead.

---

## Quick Start

```bash
pip install -r requirements.txt
python launch.py
```

To run the full local stack (llama-server, backend and Vite) with one command, use `pwsh scripts/dev-all.ps1`; Ctrl+C stops only the processes it started.

> On a local MinGW Rust toolchain, `tauri build` prints a GNU ld warning about "multiple non-default manifests". It is cosmetic: the NSIS installer is produced and runs correctly, and CI's MSVC toolchain does not emit it.

### Development workflow

`main` is protected by the GitHub ruleset **Protect main**: changes reach it through a pull request, and the **Tests** check must pass first. Workflow: make a branch, commit, push the branch, open a pull request, then merge once the check is green. Direct pushes to `main` are rejected.

The check runs Python lint/tests, the frontend typecheck/build and Vitest tests, and Rust format/lint/tests on every pull request and push to `main`. Locally, run `pwsh scripts/dev-all.ps1` for the dev stack and `npm run build:desktop` for a release build.

### Prerequisites
- **A local AI runtime** — **llama.cpp** (the only supported runtime) — `llama-server` + a GGUF vision model (7B Qwen2-VL, or lighter 2B on CPU), auto-downloaded by in-app setup (resumable downloads); documents/audio route to a compact text model (Qwen2.5-3B)
- **ExifTool 12+** — [exiftool.org](https://exiftool.org)
- **FFmpeg 6+** (including ffprobe) — [ffmpeg.org](https://ffmpeg.org)
- **fpcalc** (Chromaprint) — optional; enables audio fingerprint duplicate detection when present (`_resolve_binary_path("fpcalc")`)

---

## Why Use This?

- **No more "final_v3_actual_use_this.mp4"** — every file gets a descriptive, consistent name
- **Metadata written to the file** — not a separate spreadsheet. Your NLE reads it natively
- **Works offline** — uses the local llama.cpp runtime; no cloud API needed
- **Bulk operations** — apply categories, edit names, filter, sort — all in one table
- **Safe & reversible** — dry-run mode shows what will happen before anything changes, and the last commit batch can be rolled back
- **Duplicate detection** — visual hash (pHash), document hash (SHA-256), and audio fingerprint (Chromaprint) catch near-identical files before they clutter your library

---

## Features

### AI Analysis
- **9 prompt profiles** — General Balanced, General B-Roll, Cinematography, Motion & Overlays, Religious Landmarks, Document Naming, Spreadsheet Naming, Audio Files, and Custom
- **Automatic profile routing** — documents, spreadsheets, and audio are analyzed with their own naming profile even when a visual profile is selected (disable via `prompt_profiles.auto_route`)
- **One local AI runtime** - llama.cpp (`llama-server`, OpenAI-compatible API). Fully offline: no cloud models, no API keys, no keychain required.
- **Bring your own model** - the Models page finds models you already have and loads them with one click: GGUF files in your model folder (and any extra folders you add in Settings) and your existing `.bat`/`.cmd`/`.ps1`/`.sh` llama.cpp launcher scripts (its model, `mmproj`, context size, `-ngl`/`--cpu-moe`/quantized-cache flags and server path are read from the script). Scripts are read the way they are actually written, whatever their encoding: `set VAR=`/`export VAR=`/`$env:VAR =` assignments, `%VAR%`/`$VAR`/`${VAR:-default}` substitution, `$PSScriptRoot`/`Join-Path`, `^`/backtick/`\` line continuations, `&`/`call`/`start` prefixes, quoted paths with spaces and `--model=path` inline values. Profiles for the same model are grouped into one row with a variant selector, and a vision override is offered for models with built-in multimodal support but no projector. Setup offers the same: a first run that finds your models configures one instead of downloading a catalog model. A hardware-fit estimate reads the model's own GGUF metadata (layers, KV heads, architecture, experts) when it can and warns before a model that needs more VRAM/RAM than the machine has, with a calibrated per-asset time ("~1.5-2 min per asset" for a 35B on this laptop) so a big model is not picked for a big folder by accident. Activation runs in the background so a slow load never blocks the UI; the app restarts only the server it started, rolls the previous model back if the new one fails to load (showing the server log), and can send one test prompt. A manual file form remains under "Advanced".
- **Single-frame extraction** — one representative frame per video for accurate analysis
- **Image analysis** — downscaled in memory, no disk writes
- **Audio transcription** - local Whisper transcription for audio files and video audio tracks (model size from `model.whisper_model`, default `base`; a larger size transcribes non-English speech better; with a small size the app warns before the run and badges affected rows in Staging)
- **Document analysis** — text extraction from PDF, DOCX, XLSX, CSV, PPTX, TXT, MD, RTF

### Staging & Editing
- **Spreadsheet-like table** — edit filenames, categories, and tags inline
- **Bulk operations** — apply categories, case styles, and naming templates to selected rows
- **Search & filter** — find files by name, category, or tags instantly
- **Duplicate detection** — visual hash (pHash), document hash (SHA-256), and audio fingerprint (Chromaprint) comparison

### Naming & Organization
- **Naming templates** — `{topic}_{description}`, `{date}_{topic}`, or custom patterns
- **Case styles** — snake_case, camelCase, kebab-case, PascalCase, lowercase, title case
- **Category folders** — sort committed files into category subdirectories (on by default via `naming.sort_folders`; `--sort-folders` / `--no-sort-folders` in the CLI)
- **Metadata writing** — XMP, EXIF, ID3, Vorbis, and QuickTime tags written directly into file headers (verified in DaVinci Resolve and Premiere Pro; Windows Explorer surfaces EXIF keywords for images, not XMP for MP4)

### Configuration
- **Web-based config editor** — the Settings page reads and writes `config.json` (models, categories, extensions, prompt profiles) through `GET`/`PUT /api/config`
- **Config reset** — restore defaults from the web UI, CLI flag (`--reset-config`), or automatic recovery
- **Session persistence** — save and resume analysis sessions across app restarts
- **Undo/rollback** — revert the last commit batch (move files back, remove metadata)

### Telemetry

There is **no telemetry**. The app never collects or transmits usage data — no analytics SDK, no PostHog, no tracking events. Privacy is documented in [PRIVACY.md](PRIVACY.md).

### Security

- **Checksum-verified downloads** — every binary setup fetches (FFmpeg, ExifTool, llama.cpp runtime, GGUF models) is verified against its published SHA-256 digest before use; plain-HTTP URLs are rejected.
- **Secret redaction** — sensitive values are masked in exception messages, JSONL logs, and the Settings page JSON view.
- **No secrets stored** — the app is entirely local (llama.cpp) and stores no API keys; the OS-keychain layer was removed in v1.7.0 along with all cloud providers.
- **Loopback-only by default** — `launch.py` binds both `127.0.0.1` and `::1` and picks a free port in 8000–8010. Set `config.server.lan_expose` (or `AMR_AUTH_ENABLED=1`) for LAN use; all `/api/*` routes then require a bearer token issued at `/api/auth/token` (including reads such as config, browse, sessions and staging), and the analysis WebSocket takes it as `?token=`. `/health` and the token issuer stay public. The desktop shell adds its own per-process token boundary on top.
- **CORS and rate limiting** — `server.cors_origins` overrides the default allow-list; `AMR_RATE_LIMIT` (requests/minute, per IP) enables the optional limiter in `server/security.py`.
- **Input validation** — CSV import/export neutralizes spreadsheet formula injection; session restore schema-validates and rejects symlinks; staged filenames can never traverse directories on commit. CSV exports carry a trailing `original_path` column and imports stamp path-less rows with a unique `asset_id`, so staging selection/bulk/delete key on full path (or that id) and duplicate basenames in different folders stay distinct (`POST /api/staging/bulk`; `DESIGN.md` rule 10).
- **Log path privacy** — absolute paths are redacted from JSONL logs by default (`config.logging.redact_paths`).

### Reliability

- **Atomic config writes** — `save_config()` writes to a temp file and `os.replace`s it, so a crash mid-save can never leave a truncated `config.json`.
- **Import-safe startup** — config load/validation is deferred and non-fatal; a broken config degrades gracefully (`CONFIG_LOAD_ERROR` + a minimal fallback) instead of crashing the process at import time.
- **Single-job analysis** — the server streams one `analyze_asset_with_ai()` result per asset over the WebSocket, with one shared cancellation `threading.Event` (`server/deps.py`). Re-analysis restarts the same loop for selected files only.
- **Batch scale and recovery** - a run journal lets an interrupted batch resume where it stopped (`GET /api/analysis/resume`, with the remaining and changed files, and a Resume banner on the Analysis page); byte-identical files are analyzed once and the copies staged from that result (`_dup2` suffix, a review reason); an app-owned model server is unloaded after 10 idle minutes; retained previews are capped so a 100k-file batch stays bounded (measured: 5000 rows x 200 KB = 1.0 GB before, 40 MB after).
- **Honest replies** - a malformed answer is repaired once by resending the parse error, a failed asset is retried once (never after Stop), truncated answers get a larger budget, reasoning models retry with thinking disabled, and each request has a configurable timeout (`model.llamacpp.request_timeout_s`, default 900 s).
- **Two frames per video by default** - video analysis sends timeline-spread frames (hardware-derived default, configurable `preview.video_frames`, 1-5, in Settings), falling back to one when the server only accepts a single image; images, documents and audio are unchanged.
- **Review reasons** - a staged row can carry a small amber Review badge (wrong-looking colour versus the frame, an almost empty frame, a duplicate) with the reasons in its tooltip.
- **Works on other people's machines** - model discovery includes macOS/Linux locations, launcher scripts are read whatever their encoding (UTF-8/UTF-16 BOM, cp1252), unreadable-but-listed formats (HEIC/RAW) say so with a conversion hint, external and remote llama-servers are labelled instead of being mistaken for app-owned ones, and the Models picker warns when a launcher asks for more context than the model was trained for.
- **AI server warm-up and watchdog** - the backend starts a local llama.cpp server in the background when a GGUF is configured and the base URL is loopback; it only stops a process it spawned. If that server dies mid-session, a 15 s watchdog restarts it. The same watchdog stops an owned server after 10 idle minutes (`model.llamacpp.idle_unload_seconds`) so a model left loaded in the tray does not slow the whole PC down, and the next analysis or model test loads it again. If it still is not answering, `run_analysis()` emits an `error` event and completes with `count=0` instead of staging an empty batch.
- **Server startup** — `launch.py` picks the first free port in 8000–8010, binds `127.0.0.1` and `::1`, and opens the browser.
- **ExifTool lifecycle** — each commit opens one `ExifToolSession` and closes it in a `finally`; the batch path sends one `-execute` per file with a bounded read timeout.
- **CLI validation** — mutually-exclusive argument groups (`--export-csv`/`--import-csv`, `--rollback`/`--reset-config`, `--sort-folders`/`--no-sort-folders`) and a config-synced default case style.

---

## CLI Reference

```bash
python cli.py "path/to/your/assets" [options]
```

| Flag | Description |
|---|---|
| `dir` | Path to directory containing media files |
| `--verbose` / `-v` | Debug output (raw AI responses) |
| `--profile` / `-p` | AI prompt profile: `general_balanced`, `general_broll`, `cinematography`, `motion_overlays`, `religious_landmarks`, `document_naming`, `spreadsheet_naming`, `audio_naming`, `custom` |
| `--template` / `-t` | Naming template preset (`default`, `short`, `editorial`) or raw pattern |
| `--case-style` / `--style` | Case style (default: config `naming.case_style`, `title_case`): `snake_case`, `camelCase`, `kebab-case`, `pascal_case`, `lowercase`, `title_case` |
| `--max-chars` / `--max` | Max filename length (0 = no limit) |
| `--force` | Re-analyze all files, including previously processed ones |
| `--workers` / `-w` | Parallel extraction workers (default: CPU count) |
| `--export-csv <file>` | Export staging data to CSV after analysis |
| `--import-csv <file>` | Skip AI analysis, load staging from CSV |
| `--dry-run` | Preview commits without modifying files |
| `--metadata-only` | Write metadata without renaming |
| `--sort-folders` / `--no-sort-folders` | Override `naming.sort_folders` for this run |
| `--categories-override <file>` | JSON map of filename → forced category (used with `-y`) |
| `--rollback` | Undo the last commit batch (move files back, remove metadata) |
| `--non-interactive` / `-y` | Skip interactive prompts, auto-accept all |
| `--output <file>` | Write the commit summary JSON to `<file>` |
| `--no-progress` | Disable progress bars (pipe-friendly output) |
| `--reset-config` | Reset config.json to factory defaults and exit |
| `-r` / `--include-subdirectories` | Scan subdirectories recursively |

### CLI Workflow
1. **Extraction** — Parallel FFmpeg frame extraction with HW acceleration detection; text extraction for documents; audio transcription for audio files
2. **Analysis** — Sequential per-asset AI analysis with progress indicators and elapsed time; a transient AI failure is retried once automatically
3. **Staging Review** — Summary table, category override for uncategorized assets
4. **Execution** — Choose: `[A]pply All`, `[I]nteractive mode`, `[D]ry-run preview`, or `[C]ancel`

Interactive mode per-asset options: `[A]ccept`, `[S]kip`, `[R]e-analyze`, `[E]dit name`, `[B]ulk-apply category to remaining`, or type a custom name override.

---

## Modules

How the pieces fit together (the same architecture in text form is in `High Level Diagrammatic View.txt`):

```mermaid
flowchart LR
    subgraph Desktop["Windows desktop app (Tauri)"]
        Shell["Desktop shell<br/>window, tray, updater"]
    end
    subgraph YourMachine["Your machine"]
        SPA["React SPA<br/>Analysis, Staging, Commit"]
        API["FastAPI backend<br/>bundled, loopback only"]
        Engine["engine.py<br/>extraction, naming, metadata"]
        Llama["llama-server<br/>local AI model"]
    end
    Shell -->|"starts and serves"| API
    API -->|"serves the page"| SPA
    SPA -->|"REST + WebSocket"| API
    API --> Engine
    Engine -->|"frames, text, transcripts"| Llama
    Engine -->|"renames and tags files on Commit"| Files[("Your media files")]
```

| File | Purpose |
|---|---|
| `engine.py` | Core importable functions — config, ExifTool sessions, FFmpeg frame extraction, AI analysis, environment checks, file commits, duplicate detection, audio transcription |
| `launch.py` | Browser-mode entrypoint — picks a free loopback port, spawns uvicorn, opens the browser |
| `server/` | FastAPI backend — REST routes, WebSocket analysis streaming, auth, in-memory staging |
| `frontend/` | React (Vite + TypeScript) SPA — Analysis, Staging, Commit & Export, Sessions, Settings, Models |
| `cli.py` | CLI workflow — scan, extract, analyze, stage, commit |
| `config.json` | Single source of truth — prompt profiles (9), categories (54), model settings, naming templates, logging |

---

## Web App Features

- **Add media & analyze** — in the desktop app, drag-and-drop or the native file/folder picker; in a browser, use the server-side folder picker (browser drag-and-drop cannot expose real paths; `GET /api/browse` accepts optional `limit`/`q` with `total_*`/`truncated` counts — the picker requests a capped first page and searches server-side by name in very large folders). Then parallel FFmpeg frame extraction (single midpoint frame per video, hardware-accelerated) and sequential per-asset AI analysis with progress bars
- **Audio Transcription** — Local Whisper transcription for audio files and video audio tracks, fed into AI analysis context
- **Document Analysis** — Text extraction from PDF, DOCX, XLSX, CSV, PPTX, TXT, MD, RTF for AI analysis
- **Editable Staging Matrix** — columns: select checkbox, original filename, type (media/doc/audio), editable proposed filename, category dropdown (with custom entry), comma-separated tags, read-only summary. Search/filter above the table. Native click-to-sort column headers.
- **Bulk Category Assignment** — Select assets, pick a category (or type a custom one), apply to all checked rows at once
- **AI Prompt Profiles** — 9 built-in profiles selectable right before analysis. Changeable per run. Text assets auto-route to document/spreadsheet/audio profiles unless disabled. Shared filename-style and category-hint rules are appended centrally by the engine, so every media profile benefits from the same guidance.
- **Naming Settings** — Configurable `{category}_{topic}_{description}` pattern, case style (snake_case, camelCase, etc.), max filename length — all with live preview updates in the staging table
- **Re-analyze Selected** — Check specific rows and re-analyze only those assets without re-processing the entire batch
- **CSV Import/Export** — Export the staging table as CSV (`GET /api/staging/export`; columns end with an optional `original_path`), re-import later to restore or modify (legacy 5-column CSVs still import; the import route stamps each row with a unique `asset_id`)
- **Commit & Export** — Write metadata (XMP, QuickTime, EXIF, IPTC, ID3, Vorbis), optionally sort into category subfolders, then export CSV
- **Undo/Rollback** — "Rollback last batch" on the Commit & Export page (`POST /api/rollback`)
- **Sessions** — Save, load, and delete analysis sessions
- **Settings** — Read/write `config.json` (models, categories, extensions, prompt profiles) plus a Local model folders section (download folder shown, extra search folders added/removed, native picker in the desktop app)
- **Models** - llama.cpp runtime status, GGUF model download with progress polling, and one-click bring-your-own model activation (auto-discovered GGUF models and launcher-script profiles grouped by model with a variant selector, vision override, metadata-based hardware-fit estimate with a rough per-asset time, background activation with progress polling, rollback on a failed load, one-prompt test, manual path form under Advanced)
- **Accessibility & keyboard** — toast/progress announcements for screen readers, keyboard-operable folder-picker rows, Delete removes selected staging rows with Ctrl+Z restoring the last deleted batch (Ctrl+Z while typing still undoes text), a sidebar that collapses to an icon rail below 1100px, and reduced-motion support covering JS animation too (`MotionConfig reducedMotion="user"` + the CSS kill-switch; local rules in `DESIGN.md`)

### Pages

`Analysis` · `Staging` · `Commit & Export` · `Sessions` · `Settings` · `Models` (plus the standalone `/setup` route, outside the app shell)

### Output Directory

The CLI commits in place, into the scanned directory (or its category subfolders when `naming.sort_folders` is on). `POST /api/commit` behaves the same way when `target_dir` is omitted: each asset is renamed next to its original file. Send an explicit `target_dir` to move everything into one destination folder. Every successful server commit is recorded in the undo log, so "Rollback last batch" works for web commits too.

---

## Metadata Reference

After renaming, every file receives structured metadata written directly into its headers:

### Video & Image Metadata

| Tag | File Type | Description |
|---|---|---|
| `XMP-dc:Title` | All | File title |
| `XMP-dc:Description` | All | Visual summary from AI analysis |
| `XMP-dc:Subject` | All | Keywords as individual array elements |
| `Microsoft:Category` | All | Assigned taxonomy category |
| `QuickTime:Title/Description/Comment/Keywords` | MP4/MOV/MKV | Video-specific metadata |
| `Keys:Description/Keywords` | MP4/MOV/MKV | Additional video metadata |
| `EXIF:XPTitle/XPKeywords` | JPG/PNG | Windows Explorer tags |
| `IPTC:Keywords` | JPG/PNG | Individual keyword entries |

### Audio Metadata

| Tag | File Type | Description |
|---|---|---|
| `ID3:TIT2` | MP3, AIFF, APE | Title |
| `ID3:TALB` | MP3, AIFF, APE | Summary/description |
| `ID3:TCOM` | MP3 | Composer |
| `ID3:TSRC` | MP3, AIFF, APE | Keywords |
| `XMP-dc:Title/Description/Subject` | WAV, FLAC, OGG, WV | Title and keywords |
| `QuickTime:Title/Comment/Keywords` | M4A, AAC | Title and keywords |

### Document Metadata

| Format | Method | Notes |
|---|---|---|
| PDF | ExifTool | Title, description, keywords via EXIF fields |
| DOCX | python-docx | Title, subject, keywords via core properties |
| XLSX | openpyxl | Title, subject, keywords via document properties |
| TXT, MD, RTF, CSV, PPTX | Skip | No standard metadata support |

Compatible with **DaVinci Resolve** and **Adobe Premiere Pro**.

---

## Configuration (`config.json`)

- **`prompt_profiles`** — 9 AI prompt profiles with per-profile allowed categories, plus `active` and `auto_route` (default `true`: text assets route by type — document, spreadsheet, audio — while video/image keep the selected profile)
- **`allowed_categories`** — 54 taxonomy entries (including audio categories)
- **`cinematography`** — Reference tables for shot types, camera moves, lighting, color palettes, composition, moods
- **`model`** - Vision + text model names, temperature, `num_ctx`, `whisper_model` (`base`; one of tiny/base/small/medium/large-v3), `last_provider`, and the `llamacpp` block (`base_url`, `gguf_name`, `gguf_path`, `mmproj_path` - the projector is required for vision; optional `model_dir`, `scan_dirs`, `vision`, `ctx`, `extra_args`, `server_exe` for a model you supply yourself, and `idle_unload_seconds` - how long an app-owned server may sit unused before it is stopped to free memory, default 600, `0` keeps it loaded). **Trust note:** `extra_args` (and every flag parsed from a launcher script) is passed straight to the `llama-server` process as argv tokens (never through a shell), so it can only start that binary with those flags; all `/api/models/*` routes are auth-gated by `deps.require_auth`.
- **`preview`** — `image_max_edge` (1024), `video_grid_scale` (300), `video_frames` (absent or 0 = Auto: hardware-derived default, clamped 1-5; frames sent per video; Settings shows the suggestion), `extraction_workers` (0 = CPU count)
- **`naming`** — `case_style` (`title_case`), `max_filename_chars` (0 = unlimited), `sort_folders` (`true`)
- **`naming_templates`** — `default`/`short` = `{topic}_{description}`, `editorial` = `{date}_{topic}`; supports `{category}`, `{topic}`, `{description}`, `{date}`
- **`video_extensions`** / `image_extensions` / `document_extensions` / `audio_extensions` — Configurable file type lists (10 / 10 / 8 / 12)
- **`server`** — `lan_expose` (default `false`); optional `cors_origins` (list) overrides the default CORS allow-list. Setting `AMR_AUTH_ENABLED=1` requires a bearer token from `/api/auth/token` on all `/api/*` routes (reads and writes), and `AMR_RATE_LIMIT` enables per-IP rate limiting.
- **`logging`** — Log directory, file rotation (5 MB × 3 backups), max upload size (10 GB), `redact_paths` (default `true`)

---

## Logging

Events logged as JSON Lines to `logs/renamer_YYYY-MM-DD.jsonl`. Each line: timestamp (UTC), level, event type, filename, structured details.

---

## System Requirements

- **Python 3.10+**
- **A local AI runtime** — llama.cpp, installed by in-app setup on fresh installs (vision GGUF + required `mmproj` projector, plus a compact text model for documents/audio)
- **ExifTool 12+** in PATH (auto-installed by setup/the EXE)
- **FFmpeg 6+** (including ffprobe) in PATH (auto-installed by setup/the EXE)
- **fpcalc** (Chromaprint) — optional; audio fingerprint duplicate detection
- **Windows 10/11** (primary target; Linux/macOS compatible but untested)

---

## Support

If this tool saves you time, consider [sponsoring the project on GitHub](https://github.com/sponsors/Abdulmusawwir) — it funds development and testing. See also [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
