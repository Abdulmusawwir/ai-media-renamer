// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { formatElapsed } from "./helpers";
import { useElapsed } from "./useElapsed";

afterEach(() => {
  vi.useRealTimers();
});

describe("formatElapsed", () => {
  it("stays stable at zero and for unusable input", () => {
    expect(formatElapsed(0)).toBe("0 s");
    expect(formatElapsed(-500)).toBe("0 s");
    expect(formatElapsed(Number.NaN)).toBe("0 s");
    expect(formatElapsed(Number.POSITIVE_INFINITY)).toBe("0 s");
  });

  it("shows seconds under a minute", () => {
    expect(formatElapsed(999)).toBe("0 s");
    expect(formatElapsed(12_000)).toBe("12 s");
    expect(formatElapsed(59_900)).toBe("59 s");
  });

  it("switches to m:ss from one minute on", () => {
    expect(formatElapsed(60_000)).toBe("1:00");
    expect(formatElapsed(94_000)).toBe("1:34");
    expect(formatElapsed(3_600_000)).toBe("60:00");
  });
});

describe("useElapsed", () => {
  it("ticks once per second while startedAt is set", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T00:00:00Z"));
    const start = Date.now();
    const { result } = renderHook(() => useElapsed(start));
    expect(result.current).toBe(0);
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(vi.getTimerCount()).toBe(1);
    expect(result.current).toBe(1000);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(result.current).toBe(3000);
  });

  it("starts from the elapsed time when mounted mid-asset", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T00:00:00Z"));
    const { result } = renderHook(() => useElapsed(Date.now() - 5000));
    expect(result.current).toBe(5000);
  });

  it("stops its timer and reads zero when startedAt becomes null", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T00:00:00Z"));
    const { result, rerender } = renderHook(
      ({ startedAt }: { startedAt: number | null }) => useElapsed(startedAt),
      { initialProps: { startedAt: Date.now() as number | null } },
    );
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(result.current).toBe(1000);
    rerender({ startedAt: null });
    expect(result.current).toBe(0);
    expect(vi.getTimerCount()).toBe(0);
    act(() => {
      vi.advanceTimersByTime(5000);
    });
    expect(result.current).toBe(0);
  });

  it("keeps no timer at all when nothing is running", () => {
    vi.useFakeTimers();
    renderHook(() => useElapsed(null));
    expect(vi.getTimerCount()).toBe(0);
  });
});
