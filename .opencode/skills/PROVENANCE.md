# Vendored skills — provenance

Three skills from <https://github.com/emilkowalski/skills> are vendored here
(text files only, no scripts) for on-demand use in OpenCode sessions working
on this repo's frontend. They are **review checklists, not app runtime
dependencies**: nothing in `frontend/` imports them.

- Pinned upstream commit: `f2a50de0df80919bea4a498af1c7d2b38bce5ebf`
  ("Fix Snyk findings in fix-layout-shift", 2026-12-02)
- Vendored: 2026-12-06, from `raw.githubusercontent.com` at the pin above.
  Re-diff against that commit before upgrading; do not track `@latest`.
- Licence: MIT, Copyright (c) 2026 Emil Kowalski — see
  `LICENSE-emilkowalski-skills.txt` in this directory.

| Vendored path | Upstream path | Bytes |
| --- | --- | --- |
| `review-animations/SKILL.md` | `skills/review-animations/SKILL.md` | 8309 |
| `review-animations/STANDARDS.md` | `skills/review-animations/STANDARDS.md` | 10347 |
| `remove-animations/SKILL.md` | `skills/remove-animations/SKILL.md` | 11555 |
| `improve-animations/SKILL.md` | `skills/improve-animations/SKILL.md` | 8666 |
| `improve-animations/AUDIT.md` | `skills/improve-animations/AUDIT.md` | 8062 |
| `improve-animations/PLAN-TEMPLATE.md` | `skills/improve-animations/PLAN-TEMPLATE.md` | 2915 |

Deliberately **not** vendored: the other 18 upstream skills (Expo/Swift/
Sonner/mobile/gesture skills are off-scope for this Windows desktop app per
`prd.md`), and `fix-layout-shift`'s `scripts/shifts.cjs` (executable; review
before ever running upstream scripts). Local rules in root `DESIGN.md` and
`AGENTS.md` take precedence over these files where they conflict (e.g. the
blanket reduced-motion stance, keyboard-shortcut rules).
