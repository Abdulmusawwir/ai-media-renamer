// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

const activateMutate = vi.hoisted(() => vi.fn());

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
    },
    isLoading: false,
    isError: false,
    isFetching: false,
    refetch: vi.fn(),
  }),
  useActivateModel: () => ({ isPending: false, mutateAsync: activateMutate }),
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
  });

  it("shows the active local model and external server status", () => {
    renderPage();
    expect(screen.getByText("Running (external)")).toBeTruthy();
    expect(screen.getByText("qwen-local")).toBeTruthy();
    expect(screen.getByText("http://127.0.0.1:8080/v1")).toBeTruthy();
    expect(screen.getByText("2.00 GB")).toBeTruthy();
    expect(screen.getByText("Active")).toBeTruthy();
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
    fireEvent.click(screen.getByRole("button", { name: /activate model/i }));
    await waitFor(() => {
      expect(screen.getByText("Analysis is running")).toBeTruthy();
    });
    expect(screen.getByText("llama-server log tail")).toBeTruthy();
    expect(screen.getByText(/failed to load model/)).toBeTruthy();
  });
});
