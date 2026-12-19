/** Bulk category/tag controls for the Staging toolbar (fully controlled). */
import { Tag } from "lucide-react";

export function BulkEditBar({
  categoryOptions,
  category,
  onCategoryChange,
  newCategory,
  onNewCategoryChange,
  tag,
  onTagChange,
  onApplyCategory,
  onApplyTag,
  pending,
}: {
  categoryOptions: string[];
  category: string;
  onCategoryChange: (value: string) => void;
  newCategory: string;
  onNewCategoryChange: (value: string) => void;
  tag: string;
  onTagChange: (value: string) => void;
  onApplyCategory: () => void;
  onApplyTag: () => void;
  pending: boolean;
}) {
  return (
    <>
      <select
        aria-label="Bulk category"
        className="rounded-md border border-border bg-bg px-3 py-1.5 text-sm"
        value={category}
        onChange={(e) => onCategoryChange(e.target.value)}
      >
        <option value="">Bulk category…</option>
        {categoryOptions.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </select>
      <input
        type="text"
        aria-label="New bulk category"
        value={newCategory}
        onChange={(e) => onNewCategoryChange(e.target.value)}
        placeholder="or new category"
        className="w-36 rounded-md border border-border bg-bg px-3 py-1.5 text-sm placeholder:text-text-dim"
      />
      <button
        className="ui-btn ui-btn-secondary"
        onClick={onApplyCategory}
        disabled={pending}
      >
        <Tag size={14} /> Apply to selected
      </button>
      <input
        type="text"
        aria-label="Tag to add to selected rows"
        value={tag}
        onChange={(e) => onTagChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onApplyTag();
        }}
        placeholder="or add tag"
        className="w-32 rounded-md border border-border bg-bg px-3 py-1.5 text-sm placeholder:text-text-dim"
      />
      <button
        className="ui-btn ui-btn-secondary"
        onClick={onApplyTag}
        disabled={pending}
      >
        Add tag
      </button>
    </>
  );
}
