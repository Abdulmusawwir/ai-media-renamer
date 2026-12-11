import { describe, expect, it } from "vitest";
import type { AnalysisEvent } from "./client";
import { asEvent } from "./wsEventNarrow";

describe("asEvent", () => {
  it("returns the typed payload when the event type matches", () => {
    const data: AnalysisEvent = { type: "run_started", total: 3, run_id: "r1" };
    const event = asEvent(data, "run_started");
    expect(event).not.toBeNull();
    expect(event?.total).toBe(3);
    expect(event?.run_id).toBe("r1");
  });

  it("returns null for a different event type", () => {
    const data: AnalysisEvent = { type: "complete", count: 1, failed: 0 };
    expect(asEvent(data, "run_started")).toBeNull();
  });

  it("returns null for an event the union does not model", () => {
    const data: AnalysisEvent = { type: "some_future_event", value: 1 };
    expect(asEvent(data, "asset_error")).toBeNull();
  });

  it("narrows the fields of a matched event", () => {
    const data: AnalysisEvent = {
      type: "asset_error",
      name: "a.mp4",
      path: "C:/a.mp4",
      error: "boom",
      index: 2,
      total: 5,
    };
    const event = asEvent(data, "asset_error");
    expect(event?.error).toBe("boom");
    expect(event?.index).toBe(2);
    expect(event?.total).toBe(5);
  });
});
