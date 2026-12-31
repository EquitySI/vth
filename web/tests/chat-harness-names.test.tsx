import { describe, expect, it } from "vitest";
import type { ChatMessageRow } from "../src/design/contract/chat";
import { itemOfMessage } from "../src/design/contract/chatStream";
import { transcriptOf } from "../src/screens/chat/items";

// FINAL-7608: a harness is a name that vth reports, not one of a fixed list. A message keeps the harness it was written
// with, whatever the chat runs on now and whether the plugin of that harness is still here.

const AT = "2026-12-20T07:00:00Z";
const reply = (harness: string | null): ChatMessageRow => ({ id: "m2", role: "assistant", content: "echo", created_at: AT, harness, model: "demo-1", context: null, usage: null, attachments: null }) as ChatMessageRow;

describe("a message of a harness the app does not know", () => {
  it("is shown under its own name", () => {
    const row = itemOfMessage(reply("demo-harness"), { harness: "claude", model: "default" });
    expect(row).toMatchObject({ kind: "assistant", meta: { harness: "demo-harness", model: "demo-1" } });
  });

  it("is shown under the name of its chat when the message has none, and never as claude", () => {
    expect(itemOfMessage(reply(null), { harness: "demo-harness", model: "default" })).toMatchObject({ meta: { harness: "demo-harness" } });
  });

  it("has the display name of the row in the line under it, and its own name when no row has it", () => {
    const line = (harnessName?: (name: string) => string) =>
      transcriptOf({ messages: [reply("demo-harness")], stored: [], author: { id: "", name: "Chat" }, bots: [], ...(harnessName ? { harnessName } : {}) })[0];
    expect(line((name) => (name === "demo-harness" ? "Demo harness" : name))).toMatchObject({ line: "07:00 · Demo harness · demo-1" });
    expect(line()).toMatchObject({ line: "07:00 · demo-harness · demo-1" });
  });
});
