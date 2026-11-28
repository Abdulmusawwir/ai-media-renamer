# Handover — current repository state

Facts on disk, not conversation history. Read this before making changes.

## Current work

- Active branch: `fix/setup-first-run` (local; **not pushed**).
- Base: `main` at `14128e5` (v2.2.6 asset replacement with session/status fixes).
- Task: fix first-run setup, which downloaded the llama.cpp runtime but failed at "Starting llama.cpp server"; make the missing-AI state obvious at launch.
- Version stays **2.2.6**. The published installer still contains the previous build; this branch is not shipped yet.

## Completed on this branch

- Reordered setup: the AI model is downloaded and configured **before** the server start. A fresh install no longer tries to start llama-server with no GGUF.
- Setup failures now go to `cache/debug.log`: runtime URL errors, per-host download errors, checksum mismatches, selected model, server start result and the tail of `logs/llamacpp_server.log`.
- App shell shows a clear "AI isn't set up yet" banner with a "Set up AI now" button. In desktop mode it invokes the new `run_setup` Tauri command; in browser mode it links to Models.
- New Tauri command, ACL grant in `desktop.toml`, and handler registration; `tests/test_desktop_permissions.py` passes.

## Previously shipped on main (v2.2.6 asset replacement)

- Phase A/B guided Analysis: source switcher, relative recents, live result cards, per-file status, More options disclosure, auto-profile chip and last-run line.
- Guided steps to Review and Commit, feedback on every action, one-click session restore.
- Session restore uses the session filename and `created` timestamp; per-file status uses the full path from `asset_error`.
- Duplicate `pyinstaller` install removed from CI and the desktop build script.

## Verification performed

| Check | Command | Result |
|---|---|---|
| Python lint | `python -m ruff check .` | passed |
| Python tests | `python -m pytest -q` | 447 passed, 1 skipped |
| Version validator | `python scripts/check_versions.py --tag v2.2.6` | all versions match |
| TypeScript | `npx tsc --noEmit -p tsconfig.json` | exit 0 |
| Frontend tests | `npm test` | 8 files, 41 tests passed |
| Frontend build | `npm run build` | passed |
| Rust format | `cargo fmt --check` | exit 0 |
| Rust lint | `cargo clippy --all-targets -- -D warnings` | exit 0 |
| Rust tests | `cargo test` with GNU harness tweaks | 18 passed |
| Browser pass | Playwright on Analysis | banner and button present, button opens Models, 0 console errors |

No E2E suite exists; browser checks were manual Playwright runs. The desktop `run_setup` command needs an installed build to verify.

## Pending / uncommitted

- None at the end of the build stage. Working tree clean on `fix/setup-first-run`.

## Waiting on the user

- Approval to push, merge and replace the v2.2.6 assets again with this fix.
- Tray menu clicks: Show, Quit. Setup & Dependencies was exercised via the tray during installed testing.
- Clean-machine first-run wizard with an empty `%APPDATA%\ai-media-renamer` is still unverified.

## Warnings and hard stops

- No database, SQL migrations, cron schedules or live database exist.
- CI needs `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` secrets; local updater key is `C:\Users\AMQB\.tauri\ai-media-renamer.key`.
- `main` is protected by the **Protect main** ruleset: pull request required, `tests` check required.
- Session restore returns staged assets and an asset count only — not the AI profile or settings.
- Because the version stays 2.2.6, existing installs do not auto-update; users must reinstall manually.

## Git state to inspect first

`git status -sb` and `git log --oneline -15`. Expect setup-order and shell-banner commits on top of `14128e5`.
