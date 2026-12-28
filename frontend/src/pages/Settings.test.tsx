// @vitest-environment jsdom
import { render, screen, fireEvent, waitFor, cleanup } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { checkForUpdate, putConfig, configRef, installedRef } = vi.hoisted(() => ({
  checkForUpdate: vi.fn(),
  putConfig: vi.fn(async (v: unknown) => v),
  configRef: {
    current: {
      model: {},
      prompt_profiles: { profiles: {} },
    } as Record<string, unknown>,
  },
  installedRef: {
    current: undefined as
      | undefined
      | {
          hardware: {
            vram_total_mb: number;
            ram_mb: number;
            gpus: { name: string; vram_mb: number }[];
          };
        },
  },
}));

vi.mock("../desktop", () => ({
  isDesktop: true,
  desktop: {
    invoke: vi.fn(async (cmd: string) =>
      cmd === "get_shell_settings" ? { close_to_tray: true } : undefined
    ),
    listen: vi.fn(async () => () => undefined),
    pickFolder: vi.fn(async () => null),
    checkForUpdate,
    downloadAndInstall: vi.fn(async () => undefined),
    relaunch: vi.fn(async () => undefined),
  },
}));

vi.mock("../hooks/api", () => ({
  useConfig: () => ({
    data: configRef.current,
    dataUpdatedAt: 0,
    isLoading: false,
    refetch: vi.fn(),
  }),
  usePutConfig: () => ({ mutateAsync: putConfig, isPending: false }),
  useInstalledModels: () => ({ data: installedRef.current }),
}));

vi.mock("../store", () => ({
  useStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({
      config: configRef.current,
      setConfig: vi.fn(),
      pendingUpdateCheck: false,
      setPendingUpdateCheck: vi.fn(),
    }),
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }),
}));

import Settings from "./Settings";

const BASE_CONFIG = { model: {}, prompt_profiles: { profiles: {} } };

describe("Settings update errors", () => {
  beforeEach(() => {
    checkForUpdate.mockReset();
  });

  afterEach(() => {
    cleanup();
  });

  it("shows a failed check instead of saying everything is up to date", async () => {
    checkForUpdate.mockRejectedValueOnce(new Error("bad signature"));
    render(<Settings />);
    const button = screen.getByRole("button", { name: /check for updates/i });
    fireEvent.click(button);
    await waitFor(() => {
      expect(screen.getByText("bad signature")).toBeTruthy();
    });
    expect(screen.queryByText("You're up to date.")).toBeNull();
  });

  it("still reports when there is no update", async () => {
    checkForUpdate.mockResolvedValueOnce(null);
    render(<Settings />);
    fireEvent.click(screen.getByRole("button", { name: /check for updates/i }));
    await waitFor(() => {
      expect(screen.getByText("You're up to date.")).toBeTruthy();
    });
  });
});

describe("Settings local model folders", () => {
  beforeEach(() => {
    configRef.current = BASE_CONFIG;
    putConfig.mockClear();
  });

  afterEach(() => {
    cleanup();
  });

  it("lists the download folder and every search folder", () => {
    configRef.current = {
      model: {
        llamacpp: {
          model_dir: "D:\\Models",
          scan_dirs: ["E:\\AI\\models", "F:\\GGUF"],
        },
      },
      prompt_profiles: { profiles: {} },
    };
    render(<Settings />);

    expect(screen.getByText("D:\\Models")).toBeTruthy();
    expect(screen.getByText("E:\\AI\\models")).toBeTruthy();
    expect(screen.getByText("F:\\GGUF")).toBeTruthy();
  });

  it("reads a ;-separated scan_dirs string", () => {
    configRef.current = {
      model: { llamacpp: { scan_dirs: "E:\\AI\\models;F:\\GGUF" } },
      prompt_profiles: { profiles: {} },
    };
    render(<Settings />);

    expect(screen.getByText("E:\\AI\\models")).toBeTruthy();
    expect(screen.getByText("F:\\GGUF")).toBeTruthy();
  });

  it("adds a folder (trimmed, deduped) and saves it in the patch", async () => {
    render(<Settings />);

    const input = screen.getByLabelText("Add a model folder");
    fireEvent.change(input, { target: { value: "  E:\\AI\\models  " } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    fireEvent.change(input, { target: { value: "E:\\AI\\models" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(screen.getAllByText("E:\\AI\\models")).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: /save folders/i }));

    await waitFor(() => {
      expect(putConfig).toHaveBeenCalledWith({
        model: { llamacpp: { scan_dirs: ["E:\\AI\\models"] } },
      });
    });
  });

  it("removes a folder and saves the remaining list", async () => {
    configRef.current = {
      model: { llamacpp: { scan_dirs: ["E:\\AI\\models", "F:\\GGUF"] } },
      prompt_profiles: { profiles: {} },
    };
    render(<Settings />);

    fireEvent.click(screen.getByRole("button", { name: "Remove E:\\AI\\models" }));

    expect(screen.queryByText("E:\\AI\\models")).toBeNull();
    expect(screen.getByText("F:\\GGUF")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /save folders/i }));

    await waitFor(() => {
      expect(putConfig).toHaveBeenCalledWith({
        model: { llamacpp: { scan_dirs: ["F:\\GGUF"] } },
      });
    });
  });
});

describe("Settings video frames", () => {
  beforeEach(() => {
    installedRef.current = undefined;
    configRef.current = { ...BASE_CONFIG, preview: { video_frames: 3 } };
    putConfig.mockClear();
  });

  afterEach(() => {
    cleanup();
  });

  it("renders the configured frame count", () => {
    render(<Settings />);

    const select = screen.getByLabelText("Video frames per video") as HTMLSelectElement;
    expect(select.value).toBe("3");
  });

  it("saves the selected value through the config patch", async () => {
    render(<Settings />);

    fireEvent.change(screen.getByLabelText("Video frames per video"), {
      target: { value: "5" },
    });

    await waitFor(() => {
      expect(putConfig).toHaveBeenCalledWith({ preview: { video_frames: 5 } });
    });
  });

  it("renders Auto when no frame count has been chosen", () => {
    configRef.current = { ...BASE_CONFIG, preview: {} };
    render(<Settings />);

    const select = screen.getByLabelText("Video frames per video") as HTMLSelectElement;
    expect(select.value).toBe("auto");
    expect(screen.getByRole("option", { name: "Auto" })).toBeTruthy();
  });

  it("labels Auto with the hardware suggestion", () => {
    installedRef.current = {
      hardware: { vram_total_mb: 8 * 1024, ram_mb: 32768, gpus: [{ name: "GPU", vram_mb: 8 * 1024 }] },
    };
    configRef.current = { ...BASE_CONFIG, preview: {} };
    render(<Settings />);

    expect(screen.getByRole("option", { name: "Auto (2 for your PC)" })).toBeTruthy();
  });

  it("saves the Auto sentinel when Auto is selected", async () => {
    render(<Settings />);

    fireEvent.change(screen.getByLabelText("Video frames per video"), {
      target: { value: "auto" },
    });

    await waitFor(() => {
      expect(putConfig).toHaveBeenCalledWith({ preview: { video_frames: 0 } });
    });
  });

  it("suggests frames from the GPU memory and explains Auto", () => {
    installedRef.current = {
      hardware: { vram_total_mb: 8 * 1024, ram_mb: 32768, gpus: [{ name: "GPU", vram_mb: 8 * 1024 }] },
    };
    render(<Settings />);

    expect(screen.getByText(/Your GPU has 8.0 GB/)).toBeTruthy();
    expect(screen.getByText(/2 frames balances detail and speed/)).toBeTruthy();
    expect(screen.getByText(/Auto follows this suggestion/)).toBeTruthy();
    expect(screen.getByText(/rarely change the name of ordinary footage/)).toBeTruthy();
  });

  it("suggests more frames for a larger GPU", () => {
    installedRef.current = {
      hardware: { vram_total_mb: 40 * 1024, ram_mb: 65536, gpus: [{ name: "GPU", vram_mb: 40 * 1024 }] },
    };
    render(<Settings />);

    expect(screen.getByText(/4 frames balances detail and speed/)).toBeTruthy();
  });
});

describe("Settings whisper model", () => {
  beforeEach(() => {
    putConfig.mockClear();
  });

  afterEach(() => {
    cleanup();
  });

  it("renders the configured size", () => {
    configRef.current = { ...BASE_CONFIG, model: { whisper_model: "small" } };
    render(<Settings />);

    const select = screen.getByLabelText("Whisper model size") as HTMLSelectElement;
    expect(select.value).toBe("small");
  });

  it("defaults to base when unset or unknown, like the engine", () => {
    configRef.current = { ...BASE_CONFIG, model: {} };
    render(<Settings />);
    expect(
      (screen.getByLabelText("Whisper model size") as HTMLSelectElement).value
    ).toBe("base");

    cleanup();
    configRef.current = { ...BASE_CONFIG, model: { whisper_model: "C:/evil" } };
    render(<Settings />);
    expect(
      (screen.getByLabelText("Whisper model size") as HTMLSelectElement).value
    ).toBe("base");
  });

  it("saves the selected size through the config patch", async () => {
    configRef.current = { ...BASE_CONFIG, model: { whisper_model: "base" } };
    render(<Settings />);

    fireEvent.change(screen.getByLabelText("Whisper model size"), {
      target: { value: "medium" },
    });

    await waitFor(() => {
      expect(putConfig).toHaveBeenCalledWith({ model: { whisper_model: "medium" } });
    });
  });

  it("explains the trade-off in plain words", () => {
    configRef.current = { ...BASE_CONFIG, model: { whisper_model: "base" } };
    render(<Settings />);

    expect(screen.getByText(/Base is fine for English/)).toBeTruthy();
    expect(screen.getByText(/Urdu and other non-English speech/)).toBeTruthy();
    expect(screen.getByText(/Review badge saying so/)).toBeTruthy();
  });
});
