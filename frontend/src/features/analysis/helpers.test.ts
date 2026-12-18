import { describe, expect, it } from "vitest";

import {
  VISION_MODEL_REQUIRED,
  visionBlockReason,
} from "./helpers";

describe("visionBlockReason", () => {
  it("blocks visual files when the active model is known text-only", () => {
    expect(visionBlockReason(true, false)).toBe(VISION_MODEL_REQUIRED);
  });

  it("does not block when the active model reads images", () => {
    expect(visionBlockReason(true, true)).toBeNull();
  });

  it("does not guess when the active model is unknown", () => {
    expect(visionBlockReason(true, null)).toBeNull();
    expect(visionBlockReason(true, undefined)).toBeNull();
  });

  it("does not block a text-only queue", () => {
    expect(visionBlockReason(false, false)).toBeNull();
  });
});
