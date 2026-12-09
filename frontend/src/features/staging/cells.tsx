/** Editable staging cells (extracted from the Staging page monolith). */
import { useEffect, useRef, useState } from "react";

import { CELL_INPUT_CLASS } from "./helpers";

/**
 * Tags cell with local draft text while focused: parsing on every keystroke
 * used to swallow typed commas, making a second tag impossible to type.
 * Parses into the tag list on blur/Enter; re-syncs from the row otherwise.
 */
export function TagsCell({
  tags,
  onCommit,
  ariaLabel,
  tabIndex,
}: {
  tags: string[];
  onCommit: (tags: string[]) => void;
  ariaLabel?: string;
  tabIndex?: number;
}) {
  const [draft, setDraft] = useState(tags.join(", "));
  const focusedRef = useRef(false);
  const joined = tags.join(", ");
  useEffect(() => {
    if (!focusedRef.current) setDraft(joined);
  }, [joined]);
  return (
    <input
      aria-label={ariaLabel}
      tabIndex={tabIndex}
      className={CELL_INPUT_CLASS}
      value={draft}
      onFocus={() => {
        focusedRef.current = true;
      }}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={(e) => {
        focusedRef.current = false;
        const parsed = e.target.value
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean);
        setDraft(parsed.join(", "));
        onCommit(parsed);
      }}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}

/**
 * Category cell with inline custom entry ("+ New category..."). Typed values
 * reject path separators because the category becomes a folder name at
 * commit time (engine uses it raw).
 */
export function CategoryCell({
  value,
  options,
  onCommit,
  labelName,
  tabIndex,
}: {
  value: string;
  options: string[];
  onCommit: (category: string) => void;
  labelName?: string;
  tabIndex?: number;
}) {
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");
  if (adding) {
    return (
      <input
        autoFocus
        tabIndex={tabIndex}
        aria-label={labelName ? `New category for ${labelName}` : "New category name"}
        className={CELL_INPUT_CLASS}
        value={draft}
        placeholder="New category"
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            const v = draft.trim();
            if (v && !/[/\\:*?"<>|]/.test(v)) {
              onCommit(v);
              setAdding(false);
            }
          } else if (e.key === "Escape") {
            setAdding(false);
          }
        }}
        onBlur={() => setAdding(false)}
      />
    );
  }
  const opts = value && !options.includes(value) ? [value, ...options] : options;
  return (
    <select
      aria-label={labelName ? `Category for ${labelName}` : undefined}
      tabIndex={tabIndex}
      className={CELL_INPUT_CLASS}
      value={value}
      onChange={(e) => {
        if (e.target.value === "__new__") {
          setDraft("");
          setAdding(true);
        } else {
          onCommit(e.target.value);
        }
      }}
    >
      <option value="">—</option>
      {opts.map((c) => (
        <option key={c} value={c}>
          {c}
        </option>
      ))}
      <option value="__new__">+ New category…</option>
    </select>
  );
}
