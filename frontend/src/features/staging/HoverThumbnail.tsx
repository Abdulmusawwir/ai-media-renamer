/** Floating thumbnail preview that follows the pointer (Staging table). */
import type { RefObject } from "react";

export function HoverThumbnail({
  src,
  thumbRef,
  x,
  y,
}: {
  src: string;
  thumbRef: RefObject<HTMLDivElement | null>;
  x: number;
  y: number;
}) {
  return (
    <div
      ref={thumbRef}
      className="pointer-events-none fixed z-[60] w-48 rounded-md border border-border bg-bg-elev p-1 shadow-lg"
      style={{
        left: Math.min(x + 12, window.innerWidth - 200),
        top: Math.min(y + 12, window.innerHeight - 200),
      }}
    >
      <img
        src={src}
        alt="preview"
        className="h-40 w-full rounded object-contain"
      />
    </div>
  );
}
