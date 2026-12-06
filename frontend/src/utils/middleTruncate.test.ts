import { describe, expect, it } from "vitest";

import { middleTruncate } from "./middleTruncate";

describe("middleTruncate", () => {
  it("leaves short names unchanged", () => {
    expect(middleTruncate("clip.mp4")).toBe("clip.mp4");
    expect(middleTruncate("a".repeat(56))).toBe("a".repeat(56));
  });

  it("keeps both ends of a long filename, within the limit", () => {
    const name = `${"a".repeat(100)}_final_v2.mp4`;
    const out = middleTruncate(name);
    expect([...out]).toHaveLength(56);
    expect(out.startsWith("aaaa")).toBe(true);
    expect(out.endsWith("final_v2.mp4")).toBe(true);
    expect(out).toContain("…");
  });

  it("honours a custom max length", () => {
    const out = middleTruncate("0123456789abcdef", 10);
    expect([...out]).toHaveLength(10);
    expect(out.startsWith("01234")).toBe(true);
    expect(out.endsWith("cdef")).toBe(true);
  });

  it("does not split multi-byte characters", () => {
    const out = middleTruncate("🎬".repeat(40) + ".mp4", 20);
    expect([...out]).toHaveLength(20);
    expect(out.endsWith(".mp4")).toBe(true);
  });
});
