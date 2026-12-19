// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const startSetupMock = vi.hoisted(() => vi.fn());
const planRef = vi.hoisted(() => ({
  current: {
    use_cases: [
      { key: "photos", label: "Photos", desc: "Images", needs: ["vision_model"] },
    ],
    needs: ["vision_model"],
    recommendations: { vision: "qwen2.5vl:7b" },
    installed: { llamacpp: true, ffmpeg: true, exiftool: true },
    disk_free_bytes: 100 * 1e9,
    local_models: [] as {
      id: string;
      name: string;
      vision: boolean;
      ctx: number | null;
      source: string;
      folder?: string;
    }[],
  },
}));

vi.mock("../api/client", () => ({
  getSetupPlan: () => Promise.resolve(planRef.current),
  getSetupStatus: () =>
    Promise.resolve({
      running: false,
      success: null,
      error: null,
      profile: [],
      label: "",
      info: "",
      progress: 0,
      events: [],
    }),
  startSetup: startSetupMock,
  cancelSetup: vi.fn(),
}));

vi.mock("../store", () => ({
  useToast: () => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }),
}));

vi.mock("../desktop", () => ({ desktop: {}, isDesktop: false }));

import Setup from "./Setup";

function renderSetup() {
  return render(
    <MemoryRouter>
      <Setup />
    </MemoryRouter>
  );
}

afterEach(() => {
  cleanup();
  startSetupMock.mockClear();
  planRef.current.local_models = [];
});

describe("setup wizard: reusing existing models", () => {
  it("skips the download when models are already on this machine", async () => {
    planRef.current.local_models = [
      {
        id: "configured",
        name: "my-9b",
        vision: true,
        ctx: 32768,
        source: "Saved settings",
        folder: "D:\\gguf",
      },
    ];
    renderSetup();

    const own = await screen.findByRole("checkbox");
    expect((own as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText(/Found 1 on this machine/)).toBeTruthy();
    expect(screen.getByText(/Looking in D:\\gguf/)).toBeTruthy();

    fireEvent.click(screen.getByText("Photos"));
    fireEvent.click(screen.getByRole("button", { name: /review plan/i }));
    expect(screen.getByText(/no download/i)).toBeTruthy();
    expect(screen.getByText("my-9b")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /start setup/i }));
    await waitFor(() => expect(startSetupMock).toHaveBeenCalledWith(["photos"], true));
  });

  it("leaves the download path on when no local model was found", async () => {
    renderSetup();

    const own = await screen.findByRole("checkbox");
    expect((own as HTMLInputElement).checked).toBe(false);
    expect(screen.getByText(/Nothing is downloaded/i)).toBeTruthy();

    fireEvent.click(screen.getByText("Photos"));
    fireEvent.click(screen.getByRole("button", { name: /review plan/i }));
    expect(screen.getByText("Download plan")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /start setup/i }));
    await waitFor(() => expect(startSetupMock).toHaveBeenCalledWith(["photos"], false));
  });

  it("lets the user opt out of their own models", async () => {
    planRef.current.local_models = [
      { id: "configured", name: "my-9b", vision: true, ctx: 32768, source: "Saved settings" },
    ];
    renderSetup();

    const own = await screen.findByRole("checkbox");
    fireEvent.click(own); // untick: download the catalog model instead
    expect((own as HTMLInputElement).checked).toBe(false);

    fireEvent.click(screen.getByText("Photos"));
    fireEvent.click(screen.getByRole("button", { name: /review plan/i }));
    expect(screen.getByText("Download plan")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /start setup/i }));
    await waitFor(() => expect(startSetupMock).toHaveBeenCalledWith(["photos"], false));
  });
});
