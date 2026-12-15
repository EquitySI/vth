import { createHash } from "node:crypto";
import { describe, expect, it } from "vitest";
import { sha256Base64 } from "./sha256";

describe("sha256Base64", () => {
  it("equals the SHA-256 of node for empty, short, block-edge, long and non-ASCII texts", () => {
    const texts = ["", "abc", "a".repeat(55), "a".repeat(56), "a".repeat(64), "x".repeat(1000), "WebRTC é 漢字 \u{1F600}\r\n"];
    for (const text of texts) expect(sha256Base64(text)).toBe(createHash("sha256").update(text, "utf8").digest("base64"));
  });
  it("gives the known digest of abc", () => {
    expect(sha256Base64("abc")).toBe("ungWv48Bz+pBQUDeXa4iI7ADYaOWF3qctBD/YfIAFa0=");
  });
});
