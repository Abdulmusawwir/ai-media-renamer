// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const activateMutate = vi.hoisted(() => vi.fn());
const serverState = vi.hoisted(() => ({
  current: {
    running: true,
    owned: false,
    base_url: "http://127.0.0.1:8080/v1",
  } as {
    running: boolean;
    owned: boolean;
    base_url: string;
    local?: boolean;
  },
}));
const statusData = vi.hoisted(() => ({
  current: null as null | {
    state: string;
    message: string;
    model: string;
    vision: boolean;
    restarted: boolean;
    log_tail: string;
    started_at: number | null;
    finished_at: number | null;
    duration_ms: number | null;
  },
}));
// Per-test overrides for the installed models/profile lists (null = default).
const installedState = vi.hoisted(() => ({
  models: null as null | Record<string, unknown>[],
  profiles: null as null | Record<string, unknown>[],
}));

vi.mock("../hooks/api", () => ({
  useEnvironment: () => ({
    data: { vision_models: [], text_models: [] },
    refetch: vi.fn(),
  }),
  useModels: () => ({
    data: {
      current_provider: "llamacpp",
      providers: ["llamacpp"],
      catalog: [],
      models: [],
    },
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }),
  useDownloadModel: () => ({ isPending: false, mutateAsync: vi.fn() }),
  useInstalledModels: () => ({
    data: {
      model_dir: "C:\\models",
      models: installedState.models ?? [
        {
          name: "qwen.gguf",
          path: "C:\\models\\qwen.gguf",
          size_bytes: 2 * 1024 ** 3,
          vision: false,
          mmproj: null,
          active: true,
          fit: {
            level: "gpu",
            message: "Fits in 12 GB VRAM",
            speed: "~15 s per asset",
            model_mb: 2048,
            mmproj_mb: 0,
            kv_mb: 512,
            required_mb: 2560,
            vram_mb: 12288,
            ram_mb: 32768,
          },
          metadata: {
            architecture: "qwen2",
            expert_count: 0,
            expert_used_count: 0,
            context_length: 32768,
          },
        },
      ],
      profiles: installedState.profiles ?? [
        {
          id: "p1",
          name: "Qwen launcher",
          alias: "qwen",
          source: "C:\\scripts\\qwen.bat",
          source_name: "qwen.bat",
          model_path: "C:\\models\\qwen.gguf",
          mmproj_path: null,
          ctx: 8192,
          extra_args: "",
          server_exe: "C:\\llama\\llama-server.exe",
          vision: false,
          available: true,
          warnings: [],
          fit: {
            level: "gpu",
            message: "Small profile fits in VRAM",
            speed: "",
          },
        },
        {
          // Same GGUF as p1, different context and vision mode, different case
          // in the path: still one group on Windows.
          id: "p3",
          name: "Qwen launcher (vision, 32K)",
          alias: "qwen",
          source: "C:\\scripts\\qwen-vision.ps1",
          source_name: "qwen-vision.ps1",
          model_path: "c:\\MODELS\\Qwen.GGUF",
          mmproj_path: "C:\\models\\mmproj.gguf",
          ctx: 32768,
          extra_args: "-ngl 99",
          server_exe: "C:\\llama\\llama-server.exe",
          vision: true,
          available: true,
          warnings: [
            "The launcher asks for 32K context but this model was trained for 16K.",
          ],
          fit: {
            level: "mixed",
            message: "Bigger context needs shared memory",
            speed: "~90 s per asset",
          },
          metadata: {
            architecture: "qwen2",
            expert_count: 8,
            expert_used_count: 2,
            context_length: 16384,
          },
        },
        {
          id: "p2",
          name: "Broken launcher",
          alias: "",
          source: "C:\\scripts\\broken.ps1",
          source_name: "broken.ps1",
          model_path: "",
          mmproj_path: null,
          ctx: null,
          extra_args: "",
          server_exe: "",
          vision: false,
          available: false,
          warnings: ["Model file missing"],
        },
      ],
      active: {
        name: "qwen.gguf",
        path: "C:\\models\\qwen.gguf",
        mmproj: null,
        vision: false,
        alias: "qwen-local",
      },
      server: serverState.current,
      llamacpp: {
        found: true,
        path: "C:\\llama\\llama-server.exe",
        source: "config",
      },
      hardware: {
        gpus: [{ name: "NVIDIA RTX 4070", vram_mb: 12288 }],
        vram_total_mb: 12288,
        ram_mb: 32768,
      },
    },
    isLoading: false,
    isError: false,
    isFetching: false,
    refetch: vi.fn(),
  }),
  useActivateModel: () => ({ isPending: false, mutateAsync: activateMutate }),
  useActivateStatus: () => ({ data: statusData.current }),
  useTestModel: () => ({ isPending: false, mutateAsync: vi.fn() }),
}));

vi.mock("../store", () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn(), info: vi.fn() }),
}));

import Models from "./Models";
import { ApiError, type ModelFitLevel } from "../api/client";

const renderPage = () =>
  render(
    <MemoryRouter>
      <Models />
    </MemoryRouter>
  );

const profile = (id: string, label: string, level: ModelFitLevel) => ({
  id,
  name: label,
  alias: label,
  source: `C:\\scripts\\${id}.bat`,
  source_name: `${id}.bat`,
  model_path: `C:\\models\\${id}.gguf`,
  mmproj_path: null,
  ctx: 4096,
  extra_args: "",
  server_exe: "C:\\llama\\llama-server.exe",
  vision: false,
  available: true,
  warnings: [],
  fit: { level, message: `fit ${level}`, speed: "" },
});

const model = (name: string, level: ModelFitLevel) => ({
  name,
  path: `C:\\models\\${name}.gguf`,
  size_bytes: 1024 ** 3,
  vision: false,
  mmproj: null,
  active: false,
  fit: { level, message: `fit ${level}`, speed: "" },
  metadata: null,
});

/** Assert that the given texts appear in the document in this order. */
const textOrder = (...needles: string[]) => {
  const text = document.body.textContent ?? "";
  const positions = needles.map((needle) => text.indexOf(needle));
  expect(positions.every((position) => position >= 0)).toBe(true);
  expect(positions).toEqual([...positions].sort((a, b) => a - b));
};

describe("Models local AI", () => {
  afterEach(() => {
    cleanup();
    activateMutate.mockReset();
    statusData.current = null;
    installedState.models = null;
    installedState.profiles = null;
    serverState.current = {
      running: true,
      owned: false,
      base_url: "http://127.0.0.1:8080/v1",
    };
  });

  it("shows the active local model, hardware and external server status", () => {
    renderPage();
    expect(screen.getByText("External server")).toBeTruthy();
    expect(
      screen.getByText(/Started outside the app - this app cannot restart or unload it/)
    ).toBeTruthy();
    expect(screen.getByText("qwen-local")).toBeTruthy();
    expect(screen.getByText("http://127.0.0.1:8080/v1")).toBeTruthy();
    expect(screen.getByText("2.00 GB")).toBeTruthy();
    expect(screen.getByText("Active")).toBeTruthy();
    expect(screen.getByText(/NVIDIA RTX 4070/)).toBeTruthy();
    // The rough per-asset time sits next to the fit explanation, before a
    // big model is picked for a big folder. It reads as an estimate, with
    // the caveat on hover.
    const speed = screen.getByText("Estimated ~15 s per asset");
    expect(speed).toBeTruthy();
    expect(speed.getAttribute("title")).toMatch(/Rough estimate for this machine/);
  });

  it("says hardware is unknown for a server on another machine", () => {
    serverState.current = {
      running: true,
      owned: false,
      base_url: "http://10.0.0.5:8080/v1",
      local: false,
    };
    renderPage();
    expect(screen.getByText(/Remote server - hardware unknown/)).toBeTruthy();
    expect(screen.queryByText(/NVIDIA RTX 4070/)).toBeNull();
  });

  it("caveats fit estimates when an external server is running", () => {
    renderPage();
    expect(
      screen.getByText(/Fit and time estimates are for the model files on disk/)
    ).toBeTruthy();
  });

  it("drops the fit caveat when this app owns the server", () => {
    serverState.current = {
      running: true,
      owned: true,
      base_url: "http://127.0.0.1:8080/v1",
    };
    renderPage();
    expect(
      screen.queryByText(/Fit and time estimates are for the model files on disk/)
    ).toBeNull();
  });

  it("shows GGUF header facts and the trained-context warning", () => {
    renderPage();
    // Discovered model row: architecture + trained context, and a text model
    // says so instead of a bare dash.
    expect(screen.getByText("qwen2 · 32K max context")).toBeTruthy();
    expect(screen.getAllByText("Text only").length).toBeGreaterThan(0);
    // The 32K launcher variant is a MoE asking for more context than trained.
    fireEvent.change(
      screen.getByRole("combobox", { name: "Variant for qwen" }),
      { target: { value: "p3" } }
    );
    expect(screen.getByText("qwen2 · 2/8 experts · 16K max context")).toBeTruthy();
    expect(
      screen.getByText(/The launcher asks for 32K context but this model was trained for 16K/)
    ).toBeTruthy();
  });

  it("groups profiles of one model into one row with a variant selector", () => {
    renderPage();
    // Two profiles point at the same GGUF: one row, one selector, two variants.
    expect(screen.getByText("qwen")).toBeTruthy();
    expect(
      screen.getByRole("combobox", { name: "Variant for qwen" })
    ).toBeTruthy();
    expect(screen.getAllByRole("option")).toHaveLength(2);
    expect(screen.getByRole("option", { name: "8K · qwen.bat" })).toBeTruthy();
    expect(
      screen.getByRole("option", { name: "32K · vision · qwen-vision.ps1" })
    ).toBeTruthy();
  });

  it("activates the selected variant with only its id", async () => {
    serverState.current = {
      running: true,
      owned: true,
      base_url: "http://127.0.0.1:8080/v1",
    };
    renderPage();
    const selector = screen.getByRole("combobox", { name: "Variant for qwen" }) as HTMLSelectElement;
    expect(selector.value).toBe("p1");
    expect(screen.getByText("Small profile fits in VRAM")).toBeTruthy();

    fireEvent.change(selector, { target: { value: "p3" } });

    expect(selector.value).toBe("p3");
    expect(screen.getByText("Bigger context needs shared memory")).toBeTruthy();
    expect(screen.queryByText("Small profile fits in VRAM")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Use qwen" }));
    await waitFor(() => {
      expect(activateMutate).toHaveBeenCalledWith({ profile_id: "p3" });
    });
  });

  it("explains instead of activating while an external server runs", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Use qwen" }));

    expect(
      screen.getByText(/An external llama-server is running/)
    ).toBeTruthy();
    expect(activateMutate).not.toHaveBeenCalled();
  });

  it("sends a vision override only after the checkbox changes", async () => {
    serverState.current = {
      running: true,
      owned: true,
      base_url: "http://127.0.0.1:8080/v1",
    };
    renderPage();
    const checkbox = screen.getByRole("checkbox", {
      name: "Reads images (vision)",
    });
    expect((checkbox as HTMLInputElement).checked).toBe(false);

    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole("button", { name: "Use qwen" }));

    await waitFor(() => {
      expect(activateMutate).toHaveBeenCalledWith({
        profile_id: "p1",
        vision: true,
      });
    });
  });

  it("shows a loading banner while an activation runs", () => {
    statusData.current = {
      state: "running",
      message: "Loading the model…",
      model: "qwen.gguf",
      vision: false,
      restarted: false,
      log_tail: "",
      started_at: Date.now() / 1000,
      finished_at: null,
      duration_ms: null,
    };
    renderPage();
    expect(screen.getByText(/Loading qwen\.gguf/)).toBeTruthy();
    expect(
      screen.getByText(/Large models can take a minute or more/)
    ).toBeTruthy();
  });

  it("shows the activation error message and server log", () => {
    statusData.current = {
      state: "error",
      message: "llama-server failed to start",
      model: "",
      vision: false,
      restarted: false,
      log_tail: "llama-server: failed to load model",
      started_at: 1,
      finished_at: 2,
      duration_ms: 1000,
    };
    renderPage();
    expect(screen.getByText("llama-server failed to start")).toBeTruthy();
    expect(screen.getByText("Server log")).toBeTruthy();
    expect(screen.getByText(/failed to load model/)).toBeTruthy();
  });

  it("hides launcher profiles that are not available", () => {
    renderPage();
    expect(
      screen.getByRole("combobox", { name: "Variant for qwen" })
    ).toBeTruthy();
    expect(screen.queryByText("Broken launcher")).toBeNull();
    expect(screen.queryByText(/broken\.ps1/)).toBeNull();
  });

  it("shows the activation message and log tail on failure", async () => {
    serverState.current = {
      running: true,
      owned: true,
      base_url: "http://127.0.0.1:8080/v1",
    };
    activateMutate.mockRejectedValueOnce(
      new ApiError("API POST /api/models/activate failed: boom", 409, {
        detail: "Analysis is running",
        log_tail: "llama-server: failed to load model",
      })
    );
    renderPage();
    fireEvent.change(screen.getByPlaceholderText("C:\\models\\my-model.gguf"), {
      target: { value: "C:\\models\\broken.gguf" },
    });
    fireEvent.click(screen.getByRole("button", { name: /use this file/i }));
    await waitFor(() => {
      expect(screen.getByText("Analysis is running")).toBeTruthy();
    });
    expect(screen.getByText("llama-server log tail")).toBeTruthy();
    expect(screen.getByText(/failed to load model/)).toBeTruthy();
  });

  it("sorts launcher profiles and discovered models by fit quality", () => {
    installedState.profiles = [
      profile("p-cpu", "Launcher cpu", "cpu"),
      profile("p-gpu", "Launcher gpu", "gpu"),
      profile("p-mixed", "Launcher mixed", "mixed"),
    ];
    installedState.models = [
      model("Model too-large", "too_large"),
      model("Model mixed", "mixed"),
      model("Model gpu", "gpu"),
      model("Model cpu", "cpu"),
      model("Model unknown", "unknown"),
    ];
    renderPage();
    textOrder(
      "Launcher gpu",
      "Launcher mixed",
      "Launcher cpu",
      "Model gpu",
      "Model mixed",
      "Model cpu",
      "Model too-large",
      "Model unknown"
    );
  });

  it("recommends only the best gpu/mixed entry in each list", () => {
    installedState.profiles = [
      profile("p-cpu", "Launcher cpu", "cpu"),
      profile("p-gpu", "Launcher gpu", "gpu"),
      profile("p-gpu-second", "Launcher gpu second", "gpu"),
      profile("p-mixed", "Launcher mixed", "mixed"),
    ];
    installedState.models = [
      model("Model mixed", "mixed"),
      model("Model gpu", "gpu"),
      model("Model gpu second", "gpu"),
      model("Model cpu", "cpu"),
    ];
    renderPage();

    // One badge per list, never one per well-fitting entry.
    expect(screen.getAllByText("Recommended for your PC")).toHaveLength(2);

    const groupCard = screen.getByText("Launcher gpu").closest(".rounded-md");
    expect(groupCard).not.toBeNull();
    expect(
      within(groupCard as HTMLElement).getByText("Recommended for your PC")
    ).toBeTruthy();
    expect(
      within(
        screen.getByText("Launcher mixed").closest(".rounded-md") as HTMLElement
      ).queryByText("Recommended for your PC")
    ).toBeNull();

    const gpuRow = screen.getByText("Model gpu").closest("tr") as HTMLElement;
    expect(
      within(gpuRow).getByText("Recommended for your PC")
    ).toBeTruthy();
    expect(
      within(
        screen.getByText("Model mixed").closest("tr") as HTMLElement
      ).queryByText("Recommended for your PC")
    ).toBeNull();
  });

  it("shows no recommendation when the best fit is cpu or too large", () => {
    installedState.profiles = [
      profile("p-too", "Launcher too large", "too_large"),
      profile("p-cpu", "Launcher cpu", "cpu"),
    ];
    installedState.models = [
      model("Model too-large", "too_large"),
      model("Model cpu", "cpu"),
    ];
    renderPage();
    expect(screen.queryByText("Recommended for your PC")).toBeNull();
  });

  it("keeps the existing order inside one fit level", () => {
    installedState.profiles = [
      profile("p-gpu-b", "Launcher gpu B", "gpu"),
      profile("p-gpu-a", "Launcher gpu A", "gpu"),
    ];
    installedState.models = [
      model("Model gpu B", "gpu"),
      model("Model gpu A", "gpu"),
    ];
    renderPage();
    textOrder("Launcher gpu B", "Launcher gpu A", "Model gpu B", "Model gpu A");
  });
});
