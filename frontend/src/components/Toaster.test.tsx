// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { useStore } from "../store";
import Toaster from "./Toaster";

afterEach(() => {
  cleanup();
  useStore.setState({ toasts: [] });
});

describe("Toaster", () => {
  beforeEach(() => {
    useStore.setState({
      toasts: [{ id: 1, kind: "success", message: "Session saved." }],
    });
  });

  it("announces toasts through a polite live region", () => {
    const { container } = render(<Toaster />);
    expect(screen.getByText("Session saved.")).toBeTruthy();
    const liveRegion = container.querySelector('[aria-live="polite"]');
    expect(liveRegion).toBeTruthy();
    expect(liveRegion?.textContent).toContain("Session saved.");
  });

  it("dismisses a toast from its button", () => {
    render(<Toaster />);
    expect(useStore.getState().toasts).toHaveLength(1);
    screen
      .getByRole("button", { name: /Dismiss notification: Session saved\./ })
      .click();
    expect(useStore.getState().toasts).toHaveLength(0);
  });
});
