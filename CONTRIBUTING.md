# Contributing

Thanks for helping improve AI Media Renamer. Small, focused pull requests are easiest to review and merge quickly.

## Ways to help

- **Bug reports:** use the issue templates. Include your app version, Windows version, the steps you took, and relevant logs — from `%APPDATA%\ai-media-renamer\logs` (and `cache\debug.log` for setup failures) in the installed app. **Please remove private file names and paths from logs and screenshots before posting them.** Never attach private media files.
- **Feature ideas:** open an issue first so we can agree on scope before you build it.
- **Pull requests:** fork, branch from `main`, and open a PR (see below).

## Setting up for development

See [README_TECH.md](README_TECH.md) for the full picture. The short version:

```bash
pip install -r requirements.txt
python launch.py            # browser mode (backend + built SPA)
```

For the full local stack (llama-server, backend, and Vite dev server), use `pwsh scripts/dev-all.ps1`. For a desktop release build, use the single supported command `npm run build:desktop` (needs Node 20+ and Rust).

## Before you open a pull request

Run the same checks CI runs:

```bash
python -m ruff check .
python -m pytest -q
cd frontend && npm test && npm run build
cd src-tauri && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test
```

Please also:

- Keep the change focused — one sort of thing per PR.
- Update the docs (`README.md`, `README_TECH.md`, `docs/HANDOVER.md`, plus `DESIGN.md`/`audit.md` when UI rules or known issues change) when behaviour changes. For frontend UI work, read `DESIGN.md` first (and the vendored skills in `.opencode/skills/` if a task needs a motion audit).
- Use synthetic or temporary test files (`tmp_path` in tests). Never commit personal media, real file paths, logs with private paths, or API keys/tokens.
- Don’t bump the version number in `VERSION`, `pyproject.toml`, package files, or tags unless the maintainer asks — releases are cut deliberately.

## How merging works

`main` is protected: changes land by pull request, and the required **Tests** check must pass. A maintainer reviews every PR; expect feedback on scope and docs, not just code.

## License for contributions

By contributing code, documentation, or other material to this repository, you agree that your contribution is distributed under the [AI Media Renamer Community License](LICENSE) and that you have the right to submit it on those terms.
