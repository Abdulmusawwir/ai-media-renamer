// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ReviewBadge } from "./ReviewBadge";

afterEach(cleanup);

describe("ReviewBadge", () => {
  it("lists every reason in the tooltip", () => {
    render(
      <ReviewBadge
        reasons={[
          "colour: name says red, frame looks pink",
          "frame: little or no visible detail",
        ]}
      />,
    );
    const badge = screen.getByText("Review");
    const title = badge.getAttribute("title") ?? "";
    expect(title).toContain("colour: name says red, frame looks pink");
    expect(title).toContain("frame: little or no visible detail");
  });

  it("renders nothing without reasons (no layout shift)", () => {
    const { container } = render(<ReviewBadge reasons={[]} />);
    expect(container.innerHTML).toBe("");
  });

  it("renders nothing when the reasons field is absent", () => {
    render(<ReviewBadge />);
    expect(screen.queryByText("Review")).toBeNull();
  });
});
