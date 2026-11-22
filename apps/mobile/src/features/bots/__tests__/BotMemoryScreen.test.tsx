import React from "react";
import { render, fireEvent, waitFor, cleanup } from "@testing-library/react-native";
import { BotMemoryScreen } from "../BotMemoryScreen";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport } from "../../../api/transport";
import {
  mockMemoryList,
  mockMemoryFile,
} from "./fixtures";

const mockRouter = {
  push: jest.fn(),
  back: jest.fn(),
  setParams: jest.fn(),
};

jest.mock("expo-router", () => ({
  useRouter: () => mockRouter,
  useLocalSearchParams: () => ({ id: "analyst" }),
}));

const mockTransport: Transport = {
  run: jest.fn(),
  stream: jest.fn(),
};

jest.mock("../../../connection/provider", () => ({
  useConnection: () => ({
    transport: mockTransport,
    state: "connected",
    pairing: null,
    server: null,
    error: null,
    pair: jest.fn(),
    unpair: jest.fn(),
    retry: jest.fn(),
  }),
}));

async function renderWithTheme(component: React.ReactElement) {
  return await render(<ThemeProvider initialMode="light">{component}</ThemeProvider>);
}

describe("BotMemoryScreen (Spec 31 Section 9.2)", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    jest.clearAllMocks();
    (mockTransport.run as jest.Mock).mockReset();
  });

  it("shows loading indicator initially", async () => {
    (mockTransport.run as jest.Mock).mockReturnValue(new Promise(() => {}));
    const { getByTestId } = await renderWithTheme(<BotMemoryScreen />);
    expect(getByTestId("memory-loading")).toBeTruthy();
  });

  it("shows error state when fetching memory list fails", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: false,
      error: { code: "SERVER_ERROR", message: "Failed to load memory" },
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotMemoryScreen />);
    await waitFor(() => {
      expect(getByTestId("memory-error-state")).toBeTruthy();
      expect(getByText("Failed to load memory")).toBeTruthy();
    });
  });

  it("lists memory files with MEMORY.md first and loads file content", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "bots" && args[1] === "memory" && args[2] === "list") {
        return Promise.resolve({ ok: true, data: mockMemoryList });
      }
      if (args[0] === "bots" && args[1] === "memory" && args[2] === "show") {
        const file = args[5] || "MEMORY.md";
        return Promise.resolve({
          ok: true,
          data: {
            ...mockMemoryFile,
            file,
            text: `# Memory of ${file}\n- entry for ${file}\n`,
          },
        });
      }
      return Promise.resolve({ ok: false });
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotMemoryScreen />);

    await waitFor(() => {
      expect(getByTestId("memory-file-chip-MEMORY.md")).toBeTruthy();
      expect(getByTestId("memory-file-chip-weekly-notes.md")).toBeTruthy();
      expect(getByTestId("memory-content-card")).toBeTruthy();
      expect(getByText(/entry for MEMORY\.md/)).toBeTruthy();
    });

    // Switch to weekly-notes.md
    fireEvent.press(getByTestId("memory-file-chip-weekly-notes.md"));

    await waitFor(() => {
      expect(getByText(/entry for weekly-notes\.md/)).toBeTruthy();
    });
  });

  it("shows empty card when no memory files exist", async () => {
    (mockTransport.run as jest.Mock).mockResolvedValueOnce({
      ok: true,
      data: { bot_id: "analyst", items: [], total_bytes: 0, limit_bytes: 1048576, over_limit: false },
    });

    const { getByTestId, getByText } = await renderWithTheme(<BotMemoryScreen />);
    await waitFor(() => {
      expect(getByTestId("no-memory-card")).toBeTruthy();
      expect(getByText("No memory files yet.")).toBeTruthy();
    });
  });
});
