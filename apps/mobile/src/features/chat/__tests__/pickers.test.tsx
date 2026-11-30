import React from "react";
import { render, fireEvent, waitFor, act } from "@testing-library/react-native";
import { ChatPickers } from "../pickers";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import type { Transport, Envelope } from "../../../api/transport";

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

describe("ChatPickers (Spec 30 Section 6.10.9)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("lists every harness, disables one that is not ready with its reason, and never displays path or extra_args", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "chat" && args[1] === "harnesses") {
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.harnesses.v1",
          data: { items: [
            {
              name: "agy",
              display_name: "Antigravity",
              status: "ready",
              detected: true,
              enabled: true,
              path: "/secret/path/to/agy",
              extra_args: ["--secret-arg"],
              version: "1.0",
              default_model: "gemini-3.8-flash-low",
              login_hint: null,
              last_turn: null,
            },
            {
              name: "claude",
              display_name: "Claude Code",
              status: "disabled",
              detected: true,
              enabled: false,
              path: "/bin/claude",
              extra_args: [],
              version: "1.0",
              default_model: "haiku",
              login_hint: null,
              last_turn: null,
            },
            {
              name: "codex",
              display_name: "Codex",
              status: "not_detected",
              detected: false,
              enabled: true,
              path: null,
              extra_args: [],
              version: null,
              default_model: "gpt-4",
              login_hint: "codex login",
              last_turn: null,
            },
          ] },
        } as Envelope);
      }
      if (args[0] === "chat" && args[1] === "models") {
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.models.v1",
          data: {
            harness: "agy",
            items: [
              {
                id: "gemini-3.8-flash-low",
                name: "Gemini 3.8 Flash (Low)",
                description: "Fast",
                is_default: true,
                reasoning_levels: [],
                source: "live",
                reasoning: "",
              },
            ],
            source: "live",
            note: "Dynamic models list",
          },
        } as Envelope);
      }
      if (args[0] === "chat" && args[1] === "reasoning") {
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.reasoning.v1",
          data: {
            harness: "agy",
            model: "gemini-3.8-flash-low",
            items: [],
            source: "static",
            note: null,
          },
        } as Envelope);
      }
      return Promise.resolve({ ok: true, schema: "vt.ok.v1", data: [] } as Envelope);
    });

    const onHarnessChange = jest.fn();
    const onModelChange = jest.fn();
    const onReasoningChange = jest.fn();

    const { getByTestId, queryByText, queryByTestId, getByText, getAllByText } = await renderWithTheme(
      <ChatPickers
        selectedHarness="agy"
        selectedModel="gemini-3.8-flash-low"
        selectedReasoning={null}
        onHarnessChange={onHarnessChange}
        onModelChange={onModelChange}
        onReasoningChange={onReasoningChange}
      />
    );

    // Wait for harnesses to load
    await waitFor(() => {
      expect(getByText("agy")).toBeTruthy();
    });

    // Open harness modal
    fireEvent.press(getByTestId("harness-picker-button"));

    await waitFor(() => {
      // Ready harness displayed
      expect(getByText(/Antigravity/)).toBeTruthy();
      // A harness that is not ready is listed, disabled, with "Set up on your PC" and its login hint
      expect(getByText(/Claude Code/)).toBeTruthy();
      expect(getByText(/Codex/)).toBeTruthy();
      expect(getByTestId("harness-option-claude").props.accessibilityState.disabled).toBe(true);
      expect(getByTestId("harness-option-codex").props.accessibilityState.disabled).toBe(true);
      expect(getByTestId("harness-option-agy").props.accessibilityState.disabled).toBe(false);
      expect(getAllByText("Set up on your PC")).toHaveLength(2);
      expect(getByText("Sign in on the PC with: codex login")).toBeTruthy();
      expect(getByText("Sign-in: see the CLI's own guide.")).toBeTruthy();
      expect(getByText("Not found on the PC")).toBeTruthy();
      expect(getByText("Turned off on the PC")).toBeTruthy();
      // Neither path nor extra_args displayed
      expect(queryByText(/\/secret\/path\/to\/agy/)).toBeNull();
      expect(queryByText(/--secret-arg/)).toBeNull();
    });

    // Reasoning picker should be hidden since items is empty
    expect(queryByTestId("reasoning-picker-button")).toBeNull();
  });

  it("validates custom model id: 1 to 200 characters and must not start with '-'", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "chat" && args[1] === "harnesses") {
        return Promise.resolve({
          ok: true,
          data: { items: [{ name: "agy", display_name: "Antigravity", status: "ready", detected: true, enabled: true }] },
        });
      }
      if (args[0] === "chat" && args[1] === "models") {
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.models.v1",
          data: {
            harness: "agy",
            items: [],
            source: "live",
            note: null,
          },
        });
      }
      return Promise.resolve({ ok: true, data: [] });
    });

    const onModelChange = jest.fn();

    const { getByTestId, getByText } = await renderWithTheme(
      <ChatPickers
        selectedHarness="agy"
        selectedModel="gemini-3.8-flash-low"
        selectedReasoning={null}
        onHarnessChange={jest.fn()}
        onModelChange={onModelChange}
        onReasoningChange={jest.fn()}
      />
    );

    // Wait for load
    await waitFor(() => {
      expect(getByText("agy")).toBeTruthy();
    });

    // Open model modal
    fireEvent.press(getByTestId("model-picker-button"));

    await waitFor(() => {
      expect(getByTestId("custom-model-input")).toBeTruthy();
    });

    const input = getByTestId("custom-model-input");
    const useBtn = getByTestId("use-custom-model-button");

    // Test starts with '-'
    await act(async () => {
      fireEvent.changeText(input, "-bad-model");
    });
    fireEvent.press(useBtn);
    await waitFor(() => {
      expect(getByText("Model ID cannot start with '-'")).toBeTruthy();
    });
    expect(onModelChange).not.toHaveBeenCalled();

    // Test empty
    await act(async () => {
      fireEvent.changeText(input, "   ");
    });
    fireEvent.press(useBtn);
    await waitFor(() => {
      expect(getByText("Model ID cannot be empty")).toBeTruthy();
    });

    // Test exceeds 200 characters
    await act(async () => {
      fireEvent.changeText(input, "a".repeat(201));
    });
    fireEvent.press(useBtn);
    await waitFor(() => {
      expect(getByText("Model ID cannot exceed 200 characters")).toBeTruthy();
    });

    // Valid custom model ID
    await act(async () => {
      fireEvent.changeText(input, "my-custom-model-v2");
    });
    fireEvent.press(useBtn);
    expect(onModelChange).toHaveBeenCalledWith("my-custom-model-v2");
  });

  it("shows reasoning picker when reasoning levels are non-empty", async () => {
    (mockTransport.run as jest.Mock).mockImplementation((args: string[]) => {
      if (args[0] === "chat" && args[1] === "harnesses") {
        return Promise.resolve({
          ok: true,
          data: { items: [{ name: "claude", display_name: "Claude Code", status: "ready", detected: true, enabled: true }] },
        });
      }
      if (args[0] === "chat" && args[1] === "models") {
        return Promise.resolve({
          ok: true,
          data: {
            harness: "claude",
            items: [{ id: "opus", name: "Claude Opus", is_default: true, reasoning_levels: ["low", "medium", "high", "max"] }],
            source: "static",
            note: null,
          },
        });
      }
      if (args[0] === "chat" && args[1] === "reasoning") {
        return Promise.resolve({
          ok: true,
          schema: "vt.chat.reasoning.v1",
          data: {
            harness: "claude",
            model: "opus",
            items: ["low", "medium", "high", "max"],
            source: "static",
            note: null,
          },
        });
      }
      return Promise.resolve({ ok: true, data: [] });
    });

    const onReasoningChange = jest.fn();

    const { getByTestId } = await renderWithTheme(
      <ChatPickers
        selectedHarness="claude"
        selectedModel="opus"
        selectedReasoning="high"
        onHarnessChange={jest.fn()}
        onModelChange={jest.fn()}
        onReasoningChange={onReasoningChange}
      />
    );

    await waitFor(() => {
      expect(getByTestId("reasoning-picker-button")).toBeTruthy();
    });

    fireEvent.press(getByTestId("reasoning-picker-button"));

    await waitFor(() => {
      expect(getByTestId("reasoning-option-high")).toBeTruthy();
      expect(getByTestId("reasoning-option-max")).toBeTruthy();
    });

    fireEvent.press(getByTestId("reasoning-option-max"));
    expect(onReasoningChange).toHaveBeenCalledWith("max");
  });
});
