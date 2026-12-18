// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const stagingRef = vi.hoisted(() => ({
  current: { isLoading: false, isError: false, assets: [] as unknown[] },
}));

vi.mock("../hooks/api", () => ({
  useStaging: () => ({
    data: { assets: stagingRef.current.assets },
    isLoading: stagingRef.current.isLoading,
    isError: stagingRef.current.isError,
    error: null,
    dataUpdatedAt: 1,
    refetch: vi.fn(),
  }),
  useBulkUpdateStaging: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useImportStagingCsv: () => ({ mutateAsync: vi.fn() }),
  useSaveStaging: () => ({ mutateAsync: vi.fn(), isPending: false }),
  downloadStagingCsv: vi.fn(),
}));

import Staging from "./Staging";

function renderStaging() {
  return render(
    <MemoryRouter>
      <Staging />
    </MemoryRouter>
  );
}

afterEach(() => {
  cleanup();
  stagingRef.current = { isLoading: false, isError: false, assets: [] };
});

describe("Staging page smoke test", () => {
  it("renders the loading skeleton while staging loads", () => {
    stagingRef.current = { isLoading: true, isError: false, assets: [] };
    renderStaging();
    // The extracted loading component, not the full page shell.
    expect(screen.getByText("Loading staged assets…")).toBeTruthy();
    expect(screen.queryByText(/No staged assets yet/)).toBeNull();
  });

  it("renders the empty state when nothing is staged", () => {
    renderStaging();
    expect(screen.getByText(/No staged assets yet/)).toBeTruthy();
    expect(screen.getByRole("button", { name: /Run AI Analysis/i })).toBeTruthy();
  });
});
