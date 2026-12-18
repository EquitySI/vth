import { describe, expect, it } from "vitest";
import { chartOf, isKnownPage, parseReply, spansOf } from "./richparse";

// The Markdown a reply may carry (UX-05 slice A3): headings, quotes, pictures by id, charts, groups of links; and what it
// may not: raw HTML, a script, a `javascript:` link, an address on a network, a page the app does not have.

const CHART = { type: "line", title: "Equity", format: "percent", start: "2026-01-01", stepDays: 1, series: [{ name: "a", values: [0, 1.5, null, 2] }] };

describe("headings and quotes", () => {
  it("reads one to three # as a heading and more as text", () => {
    const blocks = parseReply("# One\n## Two\n### Three\n#### Four\n#nospace");
    expect(blocks.map((block) => block.kind)).toEqual(["heading", "heading", "heading", "p", "p"]);
    expect(blocks.map((block) => (block.kind === "heading" ? block.level : 0))).toEqual([1, 2, 3, 0, 0]);
  });

  it("joins the lines of a quote", () => {
    expect(parseReply("> one\n> two")).toEqual([{ kind: "quote", spans: [{ kind: "text", text: "one two" }] }]);
  });
});

describe("tables", () => {
  it("reads a table with links in its cells and figure columns", () => {
    const [table] = parseReply("| Rank | Alpha | Return |\n|---|---|---|\n| 1 | [rev_demo](/research/alphas/rev_demo) | +7.4 % |\n| 2 | mom_demo | -1.0 % |");
    expect(table).toMatchObject({ kind: "table", head: ["Rank", "Alpha", "Return"], numeric: [true, false, true] });
    expect(table?.kind === "table" ? table.rows[0]?.[1] : null).toEqual([{ kind: "link", text: "rev_demo", address: "/research/alphas/rev_demo" }]);
  });
});

describe("pictures", () => {
  it("names a picture of the app by id, with its alt text and caption", () => {
    expect(parseReply('![Drawdown of mom_demo](img:drawdown_mom_demo "mom_demo, January to April")')).toEqual([
      { kind: "image", id: "drawdown_mom_demo", alt: "Drawdown of mom_demo", caption: "mom_demo, January to April" },
    ]);
  });

  it("always has alt text: the caption, then a word", () => {
    expect(parseReply('![](img:a "A caption")')[0]).toMatchObject({ alt: "A caption" });
    expect(parseReply("![](img:a)")[0]).toMatchObject({ alt: "Image" });
  });

  it("never draws a picture from an address: it stays the words that were written", () => {
    for (const line of ["![x](https://example.com/a.png)", "![x](//example.com/a.png)", "![x](/assets/a.png)", "![x](javascript:alert(1))", "![x](data:image/png;base64,AAAA)"]) {
      expect(parseReply(line).map((block) => block.kind), line).not.toContain("image");
    }
  });
});

describe("charts", () => {
  it("reads a fenced block of type chart", () => {
    const [block] = parseReply(`\`\`\`chart\n${JSON.stringify(CHART)}\n\`\`\``);
    expect(block).toMatchObject({ kind: "chart", chart: { type: "line", title: "Equity", format: "percent", start: "2026-01-01", series: [{ name: "a", values: [0, 1.5, null, 2] }] } });
  });

  it("keeps a block that is not a chart as code", () => {
    for (const body of ["not json", "{}", JSON.stringify({ ...CHART, type: "pie" }), JSON.stringify({ ...CHART, series: [] }), JSON.stringify({ ...CHART, series: [{ name: "a", values: ["x"] }] })]) {
      expect(parseReply(`\`\`\`chart\n${body}\n\`\`\``)[0], body).toMatchObject({ kind: "code", lang: "chart" });
    }
  });

  it("needs a label for each bar, and no gap", () => {
    const bars = { type: "bar", series: [{ name: "n", values: [1, 2] }] };
    expect(chartOf(JSON.stringify(bars))).toBeNull();
    expect(chartOf(JSON.stringify({ ...bars, categories: ["Jan", "Feb"] }))).toMatchObject({ type: "bar", categories: ["Jan", "Feb"] });
  });

  it("draws nothing while its JSON still streams", () => {
    expect(parseReply('```chart\n{"type":"line"')).toEqual([]);
  });

  it("caps the series and the points", () => {
    const many = { type: "line", series: Array.from({ length: 9 }, (_, at) => ({ name: String(at), values: [1] })) };
    expect(chartOf(JSON.stringify(many))).toBeNull();
    expect(chartOf(JSON.stringify({ type: "line", series: [{ name: "a", values: Array.from({ length: 601 }, () => 1) }] }))).toBeNull();
  });
});

describe("code", () => {
  it("keeps the language of a fence", () => {
    expect(parseReply("```sql\nselect 1\n```")).toEqual([{ kind: "code", text: "select 1", lang: "sql" }]);
  });
});

describe("links", () => {
  it("links the pages the app has", () => {
    for (const address of ["/research/alphas/rev_demo", "/research/runs/r_5a0b9c12", "/research/datasets/binance_ohlcv_1m?view=sql", "/agents/father", "/chat?session=s_1"]) {
      expect(isKnownPage(address), address).toBe(true);
      expect(spansOf(`[x](${address})`)).toEqual([{ kind: "link", text: "x", address }]);
    }
  });

  it("keeps a page the app does not have, and an address that leaves it, as text with its address", () => {
    for (const address of ["/nowhere/x", "/", "https://example.com", "//example.com", "javascript:alert(1)", "/\\evil.example.com", "mailto:a@b.c"]) {
      expect(isKnownPage(address), address).toBe(false);
      expect(spansOf(`[x](${address})`), address).toEqual([{ kind: "text", text: `[x](${address})` }]);
    }
  });

  it("groups a line of links with its label", () => {
    expect(parseReply("Open: [rev_demo](/research/alphas/rev_demo) · [carry_demo](/research/alphas/carry_demo) - [mom_demo](/research/alphas/mom_demo)")).toEqual([
      {
        kind: "links",
        label: "Open",
        links: [
          { text: "rev_demo", address: "/research/alphas/rev_demo" },
          { text: "carry_demo", address: "/research/alphas/carry_demo" },
          { text: "mom_demo", address: "/research/alphas/mom_demo" },
        ],
      },
    ]);
  });

  it("does not group one link, or a line with words between the links", () => {
    expect(parseReply("Run: [r_1](/research/runs/r_1)")[0]?.kind).toBe("p");
    expect(parseReply("Open: [a](/research/alphas/a) and then [b](/research/alphas/b)")[0]?.kind).toBe("p");
  });
});

describe("unsafe input", () => {
  it("is text: raw HTML, a script and an event handler stay as written", () => {
    for (const line of ['<script>alert(1)</script>', '<img src=x onerror=alert(1)>', '<a href="javascript:alert(1)">x</a>', "<iframe src=//evil></iframe>"]) {
      const [block] = parseReply(line);
      expect(block).toEqual({ kind: "p", spans: [{ kind: "text", text: line }] });
    }
  });
});
