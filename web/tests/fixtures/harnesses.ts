import type { HarnessInfo } from "../../src/api/chat-types";

// `chat harnesses` and `chat models` of a fake PC, for the Settings tests.

/** `chat harnesses`: one found and on, one found and off with a failed turn, one not found. */
export const HARNESSES: HarnessInfo[] = [
  {
    name: "claude", display_name: "Claude Code", status: "ready", detected: true, path: "/usr/local/bin/claude", version: "2.1.0",
    enabled: true, default_model: "opus", extra_args: [], login_hint: "claude /login",
    last_turn: { ok: true, at: "2026-12-06T09:58:00Z", code: null, message: null },
  },
  {
    name: "codex", display_name: "Codex", status: "disabled", detected: true, path: "/opt/codex/bin/codex", version: "0.9.1",
    enabled: false, default_model: "", extra_args: ["--sandbox", "read-only"], login_hint: null,
    last_turn: { ok: false, at: "2026-12-06T07:00:00Z", code: "AUTH", message: "Not signed in: run codex login" },
  },
  {
    name: "grok", display_name: "Grok", status: "not_detected", detected: false, path: null, version: null,
    enabled: false, default_model: "", extra_args: [], login_hint: null, last_turn: null,
  },
];
export const MODELS: Record<string, string[]> = { claude: ["opus", "sonnet"], codex: ["gpt-5", "o4"] };
