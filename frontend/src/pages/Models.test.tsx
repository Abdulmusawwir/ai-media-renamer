// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const activateMutate = vi.hoisted(() => vi.fn());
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
      models: [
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
        },
      ],
      profiles: [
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
      server: {
        running: true,
        owned: false,
        base_url: "http://127.0.0.1:8080/v1",
      },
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
import { ApiError } from "../api/client";

const renderPage = () =>
  render(
    <MemoryRouter>
      <Models />
    </MemoryRouter>
  );

describe("Models local AI", () => {
  afterEach(() => {
    cleanup();
    activateMutate.mockReset();
    statusData.current = null;
  });

  it("shows the active local model, hardware and external server status", () => {
    renderPage();
    expect(screen.getByText("Running (external)")).toBeTruthy();
    expect(screen.getByText("qwen-local")).toBeTruthy();
    expect(screen.getByText("http://127.0.0.1:8080/v1")).toBeTruthy();
    expect(screen.getByText("2.00 GB")).toBeTruthy();
    expect(screen.getByText("Active")).toBeTruthy();
    expect(screen.getByText(/NVIDIA RTX 4070/)).toBeTruthy();
    // The rough per-asset time sits next to the fit explanation, before a
    // big model is picked for a big folder.
    expect(screen.getByText("~15 s per asset")).toBeTruthy();
  });

  it("activates a launcher profile with only its id", async () => {
    renderPage();
    fireEvent.click(screen.getByRole("button", { name: "Use Qwen launcher" }));
    await waitFor(() => {
      expect(activateMutate).toHaveBeenCalledWith({ profile_id: "p1" });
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
    expect(screen.getByText("Qwen launcher")).toBeTruthy();
    expect(screen.queryByText("Broken launcher")).toBeNull();
  });

  it("shows the activation message and log tail on failure", async () => {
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
});
