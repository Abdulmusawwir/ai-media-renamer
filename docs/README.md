# Documentation index

Start here. This folder has two kinds of documents, and they age
differently — that distinction matters more than any single fact below.

## Live documents (keep current)

These describe the shipped app (v2.2.6) and are updated as the code
changes:

- **[HANDOVER.md](HANDOVER.md)** — plain-English record of what is
  actually in the repository right now: what was completed, what was
  verified, what is still waiting on a human, and the hard stops.
  Read this before changing anything.
- **[DECISIONS.md](DECISIONS.md)** — the current architectural and UI
  rules (design tokens, setup flow, window behaviour, release rules).
  These are facts for the next session, not suggestions.

## Historical records (do not rewrite)

- **[superpowers/](superpowers/README.md)** — the approved Tauri
  desktop design spec (2026-11-08) and its implementation plan
  (2026-11-10) from the v2.2.0 work. Both files carry a
  "current implementation" banner at the top explaining what later
  replaced parts of the original design (no splash window, in-app
  setup instead of the Tk wizard as the desktop path, main window
  shown on launch). The bodies are kept unchanged as the audit
  trail; use the banners plus HANDOVER/DECISIONS for live behaviour.

## Elsewhere in the repo

| Document | Status |
|---|---|
| [../README.md](../README.md) | Live — project pitch, screenshots, install (the GitHub front page) |
| [../README_TECH.md](../README_TECH.md) | Live — technical reference: features, CLI flags, config, metadata, requirements |
| [../AGENTS.md](../AGENTS.md) | Live — session/contributor rules: module boundaries, commands, verification gate |
| [../DESIGN.md](../DESIGN.md) | Live — local UI rules (motion, robustness, performance) for frontend work; below `prd.md`/`AGENTS.md` in precedence |
| [../prd.md](../prd.md) | Live — product requirements and scope boundary |
| [../audit.md](../audit.md) | Live log — known bugs, orphaned code, PRD divergences (resolved entries kept struck-through as history) |
| [../CHANGELOG.md](../CHANGELOG.md) | History — release notes by version |
| [../PRIVACY.md](../PRIVACY.md) | Live — what leaves your machine (nothing, for analysis) |
| [../SECURITY.md](../SECURITY.md) | Live — supported versions and private vulnerability reporting |
| [../THIRD-PARTY.md](../THIRD-PARTY.md) | Live notices — component/model licences (regenerate at each release) |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | Live — how to contribute; GitHub surfaces it automatically |
| [../LICENSE](../LICENSE) | Terms — Community License (free use; non-commercial redistribution) |
| [../implementation_plan.md](../implementation_plan.md) | Historical — v1/v2 milestone plan (bannered) |
| [../REMEDIATION.md](../REMEDIATION.md) | Historical — v1.x Streamlit-era remediation record (bannered) |
| [../PROMOTION.md](../PROMOTION.md) | Drafts — announcement copy, tweak names/numbers before posting |
| [../High Level Diagrammatic View.txt](<../High Level Diagrammatic View.txt>) | Live — text architecture diagram |

Gitignored local working papers (`task.md`, `.opencode/pipeline/`, `.superpowers/sdd/`) also carry short index notes; they are scratch/historical by design and are not shipped.

## Rule of thumb

If a detail in a historical record disagrees with HANDOVER.md or
DECISIONS.md, the live documents win. If you change behaviour,
update the live documents in the same change — and only add a dated
banner to a historical record, never rewrite its body.
