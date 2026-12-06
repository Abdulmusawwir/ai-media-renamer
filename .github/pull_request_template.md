## Summary

<!-- What changed and why, in plain English. -->

## Checks

- [ ] `python -m ruff check .` passes
- [ ] `python -m pytest -q` passes
- [ ] Frontend tests/build pass (if frontend changed)
- [ ] Rust fmt/clippy/tests pass (if `src-tauri` changed)
- [ ] Docs updated if behaviour changed (README / README_TECH / HANDOVER)
- [ ] No private media, real paths, logs with private paths, or secrets included
- [ ] Version numbers untouched unless the maintainer requested a bump
