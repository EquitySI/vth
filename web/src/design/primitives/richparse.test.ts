import { describe, expect, it } from "vitest";
import { isAppAddress, parseReply, spansOf } from "./richparse";

describe("an address of the app", () => {
  it("is a path with its query string", () => {
    expect(isAppAddress("/")).toBe(true);
    expect(isAppAddress("/research/runs?alpha=mom_demo&sort=max_drawdown")).toBe(true);
    expect(isAppAddress("/research/datasets/sample_panel?view=sql&sql=select%20*%20from%20t")).toBe(true);
  });

  it("may be 8,000 characters long, and no longer", () => {
    expect(isAppAddress(`/${"x".repeat(7_999)}`)).toBe(true);
    expect(isAppAddress(`/${"x".repeat(8_000)}`)).toBe(false);
  });

  it("is never something that leaves the app or runs code", () => {
    for (const value of ["", "runs", "//evil.example.com", "/\\evil.example.com", "javascript:alert(1)", "data:text/html,x", "/a\nb", `/${"x".repeat(8_000)}`]) {
      expect(isAppAddress(value), value).toBe(false);
    }
  });
});

describe("a reply", () => {
  it("reads links, code and bold inside a line", () => {
    expect(spansOf("See [r_1](/research/runs/r_1), then `vth runs list` **now**.")).toEqual([
      { kind: "text", text: "See " },
      { kind: "link", text: "r_1", address: "/research/runs/r_1" },
      { kind: "text", text: ", then " },
      { kind: "code", text: "vth runs list" },
      { kind: "text", text: " " },
      { kind: "strong", text: "now" },
      { kind: "text", text: "." },
    ]);
  });

  it("keeps a link that leaves the app as the words that were written", () => {
    expect(spansOf("[here](javascript:alert) and [there](//example.com)")).toEqual([
      { kind: "text", text: "[here](javascript:alert) and [there](//example.com)" },
    ]);
  });

  it("makes a paragraph of each line, and lists of numbered and bulleted lines", () => {
    const blocks = parseReply("One\n\nTwo\n1. a\n2. b\n- c\n- d");
    expect(blocks.map((block) => block.kind)).toEqual(["p", "p", "ol", "ul"]);
    expect(blocks[2]).toMatchObject({ kind: "ol", start: 1, items: [[{ text: "a" }], [{ text: "b" }]] });
  });

  it("reads a table and knows which columns hold figures", () => {
    const [table] = parseReply("| Month | Return |\n|---|---|\n| Jan | +2.1 % |\n| Feb | -17.1 % |");
    expect(table).toMatchObject({ kind: "table", head: ["Month", "Return"], numeric: [false, true] });
    expect(table && table.kind === "table" ? table.rows : []).toHaveLength(2);
  });

  it("keeps a code block as it is, also one that never closes while it streams", () => {
    expect(parseReply("```\n| a |\n1. b\n```")).toEqual([{ kind: "code", text: "| a |\n1. b" }]);
    expect(parseReply("```\nhalf")).toEqual([{ kind: "code", text: "half" }]);
  });

  it("takes a pipe without a rule under it as text", () => {
    expect(parseReply("| not a table |")).toEqual([{ kind: "p", spans: [{ kind: "text", text: "| not a table |" }] }]);
  });
});
