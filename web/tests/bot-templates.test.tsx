import { describe, expect, it } from "vitest";
import { botFromTemplateArgv } from "../src/api/dock";

// The legacy "New bot from template" dialog of the shell is gone (SH-07): the left bar's New agent opens `/agents?new=1`,
// whose dialog is the design's. The argv of `bots create --template` stays the API's.

describe("the argv", () => {
  it("names no id: the command makes it from the name, and only the options that are given are sent", () => {
    expect(botFromTemplateArgv({ template: "quant-researcher" })).toEqual(["bots", "create", "--template", "quant-researcher"]);
    expect(botFromTemplateArgv({ template: "quant-researcher", harness: "claude", name: "QR" })).toEqual([
      "bots", "create", "--template", "quant-researcher", "--name", "QR", "--harness", "claude",
    ]);
  });
});
