/**
 * Middle-truncate a display string: keep the start AND the end visible
 * (`prefix…suffix`). Filenames that differ only at the end — the common
 * case this app exists for — stay distinguishable, unlike end-truncation
 * (DESIGN.md rule 9). Callers should still expose the full text via
 * `title`/tooltip.
 *
 * Lengths count Unicode code points, so emoji/CJK names are never split
 * mid-character.
 */
export function middleTruncate(
  value: string,
  maxLength = 56,
): string {
  const chars = [...value];
  if (chars.length <= maxLength) return value;
  const tailLength = Math.floor((maxLength - 1) / 2);
  const headLength = maxLength - 1 - tailLength;
  return `${chars.slice(0, headLength).join("")}…${chars
    .slice(chars.length - tailLength)
    .join("")}`;
}
