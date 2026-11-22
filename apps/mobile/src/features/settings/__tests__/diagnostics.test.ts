import {
  buildDiagnostics,
  extractCommandPath,
  type DiagnosticsContext,
  type DiagnosticError,
} from "../diagnostics";

describe("Diagnostics and Redaction (Spec 30 Section 6.10.10)", () => {
  describe("extractCommandPath", () => {
    it("extracts command path from array or string, ignoring arguments, options and message text", () => {
      expect(extractCommandPath(["chat", "send", "my secret chat text"])).toBe(
        "chat send"
      );
      expect(extractCommandPath("chat send --session s_123 prompt text")).toBe(
        "chat send"
      );
      expect(extractCommandPath(["runs", "show", "--", "r_backtest_1"])).toBe(
        "runs show"
      );
      expect(extractCommandPath(["pair", "ABCD-EFGH", "my-phone"])).toBe("pair");
      expect(extractCommandPath("pair ABCD-EFGH")).toBe("pair");
      expect(extractCommandPath(["unpair"])).toBe("unpair");
      expect(extractCommandPath(["version"])).toBe("version");
    });
  });

  describe("buildDiagnostics and Redaction Acceptance Test", () => {
    it("builds diagnostics after a pairing, a chat send, and a failed pair, asserting token, code, and chat text do not occur", () => {
      const secretToken = "device-token-secret-xyz-9876543210abcdef";
      const pairingCode = "WXYZ-1234";
      const secretChatPrompt = "Please generate an alpha that buys every dip at 2am";

      const recentErrors: DiagnosticError[] = [
        {
          time: "2026-11-22T05:00:00.000Z",
          kind: "PAIR_CODE_INVALID",
          code: "PAIR_CODE_INVALID",
          command: `pair ${pairingCode}`,
        },
        {
          time: "2026-11-22T05:01:00.000Z",
          kind: "CONFIG_ERROR",
          code: "CONFIG_ERROR",
          command: `chat send --prompt "${secretChatPrompt}"`,
        },
        {
          time: "2026-11-22T05:02:00.000Z",
          kind: "NETWORK",
          code: "TIMEOUT",
          command: ["runs", "show", "--id", "r_abc123"],
        },
      ];

      const ctx: DiagnosticsContext = {
        appVersion: "0.1.0",
        connectionState: "connected",
        pairing: {
          scheme: "http",
          host: "192.168.1.100",
          port: 8765,
          deviceId: "d_client_device_42",
          deviceName: "Trading Phone",
          serverName: "workstation-alpha",
          serverVersion: "0.1.0",
          homeLabel: "trading-home",
          pairedAt: "2026-11-22T04:30:00.000Z",
        },
        server: {
          name: "workstation-alpha",
          version: "0.1.0",
          home_label: "trading-home",
        },
        serverVersion: "v0.1.0 (engine 0.1.0, python 3.12.3)",
        recentErrors,
      };

      const diagnosticsText = buildDiagnostics(ctx);

      // Verify required fields are present in key: value per line format
      expect(diagnosticsText).toContain("app_version: 0.1.0");
      expect(diagnosticsText).toContain("platform: ");
      expect(diagnosticsText).toContain("os_version: ");
      expect(diagnosticsText).toContain("connection_state: connected");
      expect(diagnosticsText).toContain("server_name: workstation-alpha");
      expect(diagnosticsText).toContain("host:port: 192.168.1.100:8765");
      expect(diagnosticsText).toContain("address_class: lan");
      expect(diagnosticsText).toContain("device_id: d_client_device_42");
      expect(diagnosticsText).toContain("server_version: v0.1.0 (engine 0.1.0, python 3.12.3)");
      expect(diagnosticsText).toContain("errors:");
      expect(diagnosticsText).toContain("2026-11-22T05:00:00.000Z PAIR_CODE_INVALID PAIR_CODE_INVALID pair");
      expect(diagnosticsText).toContain("2026-11-22T05:01:00.000Z CONFIG_ERROR CONFIG_ERROR chat send");
      expect(diagnosticsText).toContain("2026-11-22T05:02:00.000Z NETWORK TIMEOUT runs show");

      // Critical acceptance check: Grep for secrets, tokens, pairing codes, and chat prompts
      expect(diagnosticsText).not.toContain(secretToken);
      expect(diagnosticsText).not.toContain("secret-xyz");
      expect(diagnosticsText).not.toContain(pairingCode);
      expect(diagnosticsText).not.toContain("WXYZ");
      expect(diagnosticsText).not.toContain(secretChatPrompt);
      expect(diagnosticsText).not.toContain("buys every dip");

      // Regex grep verification
      expect(diagnosticsText).not.toMatch(new RegExp(secretToken, "i"));
      expect(diagnosticsText).not.toMatch(new RegExp(pairingCode, "i"));
      expect(diagnosticsText).not.toMatch(/buys every dip/i);
    });

    it("handles null pairing gracefully", () => {
      const ctx: DiagnosticsContext = {
        appVersion: "0.1.0",
        connectionState: "unpaired",
        pairing: null,
        server: null,
      };

      const text = buildDiagnostics(ctx);
      expect(text).toContain("connection_state: unpaired");
      expect(text).toContain("server_name: none");
      expect(text).toContain("host:port: none");
      expect(text).toContain("address_class: none");
      expect(text).toContain("device_id: none");
      expect(text).toContain("server_version: none");
    });

    it("bounds error reporting to maximum last 10 errors", () => {
      const errors: DiagnosticError[] = [];
      for (let i = 1; i <= 15; i++) {
        errors.push({
          time: `2026-11-22T05:00:${i.toString().padStart(2, "0")}.000Z`,
          kind: "SERVER",
          code: `ERR_${i}`,
          command: "runs show",
        });
      }

      const ctx: DiagnosticsContext = {
        appVersion: "0.1.0",
        connectionState: "connected",
        pairing: null,
        server: null,
        recentErrors: errors,
      };

      const text = buildDiagnostics(ctx);
      expect(text).not.toContain("ERR_1 ");
      expect(text).not.toContain("ERR_5 ");
      expect(text).toContain("ERR_6 runs show");
      expect(text).toContain("ERR_15 runs show");
    });
  });
});
