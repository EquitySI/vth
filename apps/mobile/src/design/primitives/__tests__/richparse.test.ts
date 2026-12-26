import { firstBlocks, isAppAddress, parseReply, spansOf } from "../richparse";

describe("an address of the app", () => {
  it("is a path with its query string", () => {
    expect(isAppAddress("/")).toBe(true);
    expect(isAppAddress("/runs?alpha=mom_demo&sort=max_drawdown")).toBe(true);
    expect(isAppAddress("/datasets/sample_panel?view=sql&sql=select%20*%20from%20t")).toBe(true);
  });

  it("may be 8,000 characters long, and no longer", () => {
    expect(isAppAddress(`/${"x".repeat(7_999)}`)).toBe(true);
    expect(isAppAddress(`/${"x".repeat(8_000)}`)).toBe(false);
  });

  it("is never something that leaves the app or runs code", () => {
    for (const value of ["", "runs", "//evil.example.com", "/\\evil.example.com", "javascript:alert(1)", "data:text/html,x", "/a\nb", `/${"x".repeat(8_000)}`]) {
      expect([value, isAppAddress(value)]).toEqual([value, false]);
    }
  });
});

describe("a reply", () => {
  it("reads links, code and bold inside a line", () => {
    expect(spansOf("See [r_1](/runs/r_1), then `vth runs list` **now**.")).toEqual([
      { kind: "text", text: "See " },
      { kind: "link", text: "r_1", address: "/runs/r_1" },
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

describe("the parts of a longer reply", () => {
  it("reads headings, quotes, pictures and the language of code", () => {
    expect(parseReply("# Big #\n## Middle\n#### Small\n#none\n> one\n> two\n![Drawdown](img:dd \"January\")\n```SQL\nselect 1\n```")).toEqual([
      { kind: "heading", level: 1, spans: [{ kind: "text", text: "Big" }] },
      { kind: "heading", level: 2, spans: [{ kind: "text", text: "Middle" }] },
      { kind: "heading", level: 3, spans: [{ kind: "text", text: "Small" }] },
      { kind: "p", spans: [{ kind: "text", text: "#none" }] },
      { kind: "quote", spans: [{ kind: "text", text: "one two" }] },
      { kind: "image", id: "dd", alt: "Drawdown", caption: "January" },
      { kind: "code", text: "select 1", lang: "sql" },
    ]);
  });

  it("never makes a picture of an address", () => {
    expect(parseReply("![x](https://example.com/a.png)")).toEqual([{ kind: "p", spans: [{ kind: "text", text: "![x](https://example.com/a.png)" }] }]);
  });

  it("makes a group of a line of links only", () => {
    expect(parseReply("Open: [a](/runs/a) · [b](/runs/b)")).toEqual([{ kind: "links", label: "Open", links: [{ text: "a", address: "/runs/a" }, { text: "b", address: "/runs/b" }] }]);
    expect(parseReply("Open: [a](/runs/a) and [b](/runs/b)")[0]).toMatchObject({ kind: "p" });
  });

  it("reads a chart when its JSON is whole and right, and shows any other as it was written", () => {
    const chart = (spec: unknown) => `\`\`\`chart\n${JSON.stringify(spec)}\n\`\`\``;
    const good = { type: "line", title: "Equity", format: "percent", start: "2026-01-01", series: [{ name: "a", values: [0, null, 2] }] };
    expect(parseReply(chart(good))).toMatchObject([{ kind: "chart", chart: { title: "Equity", stepDays: 1 } }]);
    for (const bad of [null, { ...good, type: "pie" }, { ...good, series: [] }, { ...good, series: [{ name: "a", values: ["1"] }] }, { ...good, type: "bar" }]) {
      expect(parseReply(chart(bad))).toMatchObject([{ kind: "code", lang: "chart" }]);
    }
    expect(parseReply('```chart\n{"type": "line", "ser')).toEqual([]);
  });

  it("fills the cells a row lacks and leaves out those it has too many of", () => {
    const [table] = parseReply("| A | B | C |\n|---|:-:|--:|\n| 1 |\n| 1 | 2 | 3 | 4 |\n||");
    expect(table).toMatchObject({ kind: "table", rows: [[[{ text: "1" }], [], []], [[{ text: "1" }], [{ text: "2" }], [{ text: "3" }]], [[], [], []]] });
  });

  it("shows a table that is too wide for a phone as it was written", () => {
    const wide = [`|${"a|".repeat(40)}`, `|${"--|".repeat(40)}`, `|${"1|".repeat(40)}`].join("\n");
    expect(parseReply(wide)).toEqual([{ kind: "code", text: wide }]);
  });

  it("keeps marks that open and never close as text", () => {
    for (const text of ["[a", "[a](", "[a](/b c)", "[](/b)", "`a", "**a", "**a*b**", "*a*", "a ** b", "``"]) {
      expect(spansOf(text)).toEqual([{ kind: "text", text }]);
    }
    expect(spansOf("")).toEqual([]);
  });

  it("draws a long reply in steps, and loses nothing of it", () => {
    const text = Array.from({ length: 1_000 }, (_, at) => `Line ${at}`).join("\n");
    const first = firstBlocks(text, 100);
    expect(first.more).toBe(true);
    expect(first.blocks.length).toBeLessThan(110);
    expect(firstBlocks(text, 10_000)).toEqual({ blocks: parseReply(text), more: false });
    const long = `${"word ".repeat(6_000)}end`;
    const parts = parseReply(long);
    expect(parts.length).toBeGreaterThan(2);
    expect(parts.map((block) => (block.kind === "p" ? block.spans.map((span) => span.text).join("") : "")).join("")).toBe(long);
    expect(parseReply("- a\n".repeat(250)).map((block) => (block.kind === "ul" ? block.items.length : 0))).toEqual([100, 100, 50]);
  });

  it.each(["[", "[a](", "[a](/b", "]", "`", "``", "*", "**", "**a", "#", "# ", "# #", ">", "> ", "|", "| ", "|-", "- ", "  ", "1. ", "```\n", "|a|\n|-|\n", "![", "![](img:a", "a: [", "[a](/b)", "\u00a0", "Open: [a](/b) "])(
    "reads 200 KB of %j quickly",
    (piece) => {
      const text = piece.repeat(Math.ceil(200_000 / piece.length));
      // A busy computer can stop one reading for seconds; a parser that is slow is slow in each of them.
      let fastest = Infinity;
      for (let reading = 0; reading < 5 && fastest >= 1_000; reading += 1) {
        const start = performance.now();
        parseReply(text);
        parseReply(`x${text}x`);
        fastest = Math.min(fastest, performance.now() - start);
      }
      expect(fastest).toBeLessThan(1_000);
    },
  );
});
