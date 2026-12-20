# DESIGN.md — local UI rules (motion, robustness, performance)

Read this before building or changing frontend UI. It distils the vendored
Emil Kowalski skills in `.opencode/skills/` (MIT — see
`.opencode/skills/PROVENANCE.md`) into rules for **this** app: a dense,
keyboard-first Windows desktop tool (Tauri + browser mode), not a consumer
or mobile product.

**Precedence:** `prd.md` (scope) and `AGENTS.md` (module boundaries,
Windows constraints, shortcut rules) outrank this file. Where a vendored
skill disagrees with them — or with the rules below — the local rule wins.
In particular: `prd.md` rules out mobile/tablet layouts, and the blanket
`prefers-reduced-motion` kill-switch in `styles.css` is deliberately
stricter than the skills' gentler-opacity approach. Do not regress it.

## Motion rules

1. **Keyboard-triggered and 100+/day actions never animate** — no enter,
   exit, or stagger motion on shortcuts (Ctrl+Enter/S/Delete, Ctrl+Z undo,
   Escape), page switches, sidebar navigation, or table data loads.
   (Localises the `remove-animations` gate; matches `AGENTS.md`.)
2. **Entrances use a strong ease-out, never ease-in.** Shared token:
   `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)` in `:root`. Framer Motion
   transitions that stay should pass `ease: [0.23, 1, 0.32, 1]`.
3. **UI motion ≤ 300ms** (toasts/popovers ~200ms); frequent surfaces
   ≤150ms, opacity-only. No per-item stagger on anything loaded daily —
   fade the group as one, if at all.
4. **Animate only `transform`/`opacity`.** Never `width`/`height`/`top`
   (progress bars use `scaleX` with `origin-left`). Documented exceptions
   only, with a comment saying why.
5. **Never `scale(0)`, never `transition: all`.** Popovers/tooltips scale
   from ~0.97 anchored to their trigger, exits faster than entrances and
   back out the way they entered.
6. **Buttons get `:active` press feedback** (`scale(0.97)` on `.ui-btn`),
   included in the transition list.
7. **JS motion must respect reduced motion.** CSS covers stylesheets only;
   Framer Motion is wrapped in `<MotionConfig reducedMotion="user">`
   (`main.tsx`) — keep it that way.
8. **Toasts keep the current behaviour:** one root `<Toaster/>`, polite
   `aria-live`, click-dismiss X always available, stack capped at 5
   (the oldest *non-error* is dropped first, so unread errors survive a
   burst), success/info auto-dismiss after 5s (errors stay until
   dismissed — they often carry diagnostics), exits faster than
   entrances. Z-order: tooltip (50) < staging hover preview (60) <
   toaster (70).

## Robustness rules (worst-case data first)

9. **Middle-truncate long names** (`prefix…suffix` + `title`/tooltip with
   the full text). Files that differ at the *end* of the name must stay
   distinguishable; flex children need `min-w-0`.
10. **Selection and bulk actions key on full path, never bare filename.**
    Same-named files in different folders are different rows
    (`Staging.tsx`, `POST /api/staging/bulk`). Path-less rows (CSV imports)
    get a server-assigned `asset_id` at import and key on that; CSV
    export/import also carries `original_path` so analysed assets keep
    their path identity across a round-trip.
11. **Cap or virtualize long lists.** Folder/result pickers must not render
    10,000 rows into the DOM; reuse the TanStack Virtual pattern from
    Staging, or render a first slice with an explicit "show more".
12. **Test with realistic worst cases through the real data path:** 255-char
    names, unicode/emoji, duplicate basenames, empty/one/huge folders,
    failed and partial analysis results. Report before fixing.

## Performance rules

13. **No per-frame React state for pointer motion** — move previews via
    `ref` style writes, not `setState` on every mousemove.
14. **Virtual rows are single-line or measured** (fixed 44px estimate +
    `measureElement`, or truncation that guarantees one line) so scroll
    position never jumps.
15. **Reserve space before content arrives** (skeletons matched to real
    row heights, stable scrollbar gutters). Prove layout fixes with a
    before/after recording on a narrow window, not by feel.

## Recovery and destructive actions

16. **Destructive or irreversible actions confirm first**, with the
    concrete scope (count, destinations, collisions) in the dialog and
    Cancel focused first. Rows hidden by a filter get an explicit
    "all vs visible only" choice, never a silent guess.
17. **Never silently restart work to recover from a drop.** Reattach to
    the existing run (run id + last event sequence) and show what is
    happening ("reconnecting to catch up…"); if history expired, sync the
    authoritative server state instead of guessing from local state.
18. **Long-running work stays honest when it stops:** a terminal row
    states kept / failed / not started, and a cancel button disables with
    the reason ("stopping after this file") instead of pretending.

## Shared UI primitives

Use these instead of re-inlining the same markup (`frontend/src/ui/` unless noted).

### Inventory

- `SmallButton` - compact `.ui-btn` at 4px/10px padding; variants secondary,
  primary, danger; optional 14px icon. Used in Analysis, Commit, Models,
  Settings, plus InlineError, ShortcutsHelp, LostConnectionBanner,
  HiddenActionBanner, SaveStatusBadge.
- `InlineError` - error row with optional Retry (renders a `SmallButton`).
  Used in Commit, Models, Sessions, Settings, Setup, Staging.
- `EmptyState` - `.ui-empty` body; callers keep their own table cell or
  section wrapper. Used in Commit, Models, Sessions, Staging.
- `ProgressBar` - clamped value, `scaleX` animation only (never width). Used
  in Analysis, Models, Setup.
- Table class constants in `ui/table.ts` - shell, table, head row, head cell,
  right-aligned head cell. Used in Commit, Models, Sessions; Staging uses
  `TABLE_CLASS` and `TABLE_HEAD_ROW_CLASS` only.
- `ConfirmDialog`, `ShortcutsHelp`, `Tooltip`, `Skeleton`, `PageHeader`,
  `RouteSkeleton` (`components/`).

### Not yet covered

- Full-size `ui-btn ui-btn-*` buttons are still inlined across Analysis,
  Commit, Models, Sessions, Settings, Setup, StartupError (`SmallButton` only
  covers the compact size).
- `ui-empty` markup is still hand-written in DirectoryPicker and CategoryChart.
- `ui-inline-error` is still hand-written for the Settings update error.
- Staging's table shell and sticky header cells differ from the shared
  constants (max-height scroll container, sticky header), so they stay local.

When a new duplicate of one of these patterns appears, extend the primitive
rather than copy its classes.

## When in doubt

Run the vendored skills as read-only audits first
(`improve-animations`, `remove-animations`, `review-animations` in
`.opencode/skills/`), gate every candidate through rule 1, and record
findings in `task.md`/`audit.md` per the `AGENTS.md` Verification Gate.
Adding motion needs a named purpose (feedback, spatial consistency,
preventing a jarring change) — "it feels nicer" is not a purpose here.
