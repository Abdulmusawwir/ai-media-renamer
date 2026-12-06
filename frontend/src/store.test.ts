import { afterEach, describe, expect, it, vi } from "vitest";

import { MAX_TOASTS, useStore } from "./store";

afterEach(() => {
  vi.useRealTimers();
  useStore.setState({ toasts: [] });
});

describe("toast stewardship (DESIGN.md rule 8)", () => {
  it("caps the toast stack, keeping the newest", () => {
    for (let i = 0; i < MAX_TOASTS + 2; i++) {
      useStore.getState().pushToast("info", `n${i}`);
    }
    const toasts = useStore.getState().toasts;
    expect(toasts).toHaveLength(MAX_TOASTS);
    expect(toasts[toasts.length - 1].message).toBe(`n${MAX_TOASTS + 1}`);
  });

  it("retains unread errors when the cap evicts older toasts", () => {
    useStore.getState().pushToast("error", "must not be evicted");
    for (let i = 0; i < MAX_TOASTS + 2; i++) {
      useStore.getState().pushToast("info", `n${i}`);
    }
    const toasts = useStore.getState().toasts;
    expect(toasts).toHaveLength(MAX_TOASTS);
    expect(toasts[0].message).toBe("must not be evicted");
  });

  it("drops the oldest error only when every retained toast is an error", () => {
    for (let i = 0; i < MAX_TOASTS + 2; i++) {
      useStore.getState().pushToast("error", `e${i}`);
    }
    const toasts = useStore.getState().toasts;
    expect(toasts.map((t) => t.message)).toEqual([
      "e2",
      "e3",
      "e4",
      "e5",
      "e6",
    ]);
  });

  it("auto-dismisses success/info but keeps errors for manual dismissal", () => {
    vi.useFakeTimers();
    useStore.getState().pushToast("success", "done");
    useStore.getState().pushToast("error", "diagnostics you must read");
    expect(useStore.getState().toasts).toHaveLength(2);

    vi.advanceTimersByTime(5000);

    const remaining = useStore.getState().toasts;
    expect(remaining).toHaveLength(1);
    expect(remaining[0].kind).toBe("error");
  });
});
