# Handover — current repository state

Facts on disk, not conversation history. Read this before making changes.

## Current work

- `main` at `0fd53c5` (PR #19). Clean working tree.
- Version stays **2.2.6** by explicit instruction: the release assets were replaced again with this build. Check the GitHub release for the current installer.
- Task complete: first-run setup now installs the AI model before starting llama-server, logs failures, and the app shows a one-click "Set up AI now" banner when AI is missing.

## What shipped

- Setup order: model download/configure runs before the server start. A fresh install no longer fails at "Starting llama.cpp server" with no GGUF.
- Failure logging in `cache\debug.log`: runtime URLs, per-host errors, checksum mismatches, selected model, server result and the tail of `logs\llamacpp_server.log`.
- App shell banner with "Set up AI now". Desktop invokes the new `run_setup` Tauri command (ACL granted); browser mode links to Models.
- Earlier in this release: Phase A/B guided Analysis, session restore by filename, per-file status by full path, and removal of the duplicate PyInstaller install.

## Verification performed

| Check | Command | Result |
|---|---|---|
| Python lint | `python -m ruff check .` | passed |
| Python tests | `python -m pytest -q` | 447 passed, 1 skipped |
| Version validator | `python scripts/check_versions.py --tag v2.2.6 --latest-json dist/latest.json` | all versions match |
| TypeScript | `npx tsc --noEmit -p tsconfig.json` | exit 0 |
| Frontend tests | `npm test` | 8 files, 41 tests passed |
| Frontend build | `npm run build` | passed |
| Rust format | `cargo fmt --check` | exit 0 |
| Rust lint | `cargo clippy --all-targets -- -D warnings` | exit 0 |
| Rust tests | `cargo test` with GNU harness tweaks | 18 passed |
| PR #19 checks | CodeQL + 4 Analyze jobs + required `tests` | all green |
| Installer signature | minisign verification with configured public key | verified |
| Installed build | Playwright over CDP | banner and button present, 0 console errors; button spawned `AIMediaRenamerBackend.exe --setup` |
| Setup order | stubbed download/start integration run | model download before server start, setup completed |
| Model URL check | HTTP HEAD for the selected GGUF | 200, 4.68 GB |

No E2E suite exists; browser checks were manual Playwright runs. The full model download was intentionally not performed at the user's request. No GGUF file was left behind and the config is unchanged (`runtime=""`, no `gguf_path`).

## Waiting on the user

- Run setup from the new banner and let the model download finish; it is ~4.7 GB plus a ~0.7 GB projector on this GPU-capable machine.
- Literal tray menu clicks for Show and Quit. Setup & Dependencies was exercised via the new in-app button.
- Clean-machine first-run wizard with an empty `%APPDATA%\ai-media-renamer`.

## Warnings and hard stops

- No database, SQL migrations, cron schedules or live database exist.
- CI needs `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`; local updater key is `C:\Users\AMQB\.tauri\ai-media-renamer.key`.
- `main` is protected by the **Protect main** ruleset: pull request required, `tests` check required.
- Session restore returns staged assets and an asset count only — not the AI profile or settings.
- Because the version stays 2.2.6, existing installs do not auto-update; users must reinstall manually.
- Setup failures are in `cache\debug.log` and `logs\llamacpp_server.log`; the wizard itself shows only a short summary.

## Git state to inspect first

`git status -sb` and `git log --oneline -15`. Expect `0fd53c5` on `main`.
