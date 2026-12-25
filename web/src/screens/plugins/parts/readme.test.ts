import { describe, expect, it } from "vitest";
import drawing from "./Readme.tsx?raw";
import { linkAddress, parseReadme, plainText, readmeBlocks, README_LIMIT, type Block, type Inline } from "./readme";

// The parser of a plugin's README (FINAL-5112): every row of the table of hostile READMEs of the plan on #1154 with the
// result it names, the shape of ordinary markdown, and the 32 inputs that would be slow for a careless parser.

/** One line per block: what a reader sees. `[a](x)` is a link, `*a*` a word in bold, `!a!` a picture shown as `file`. */
const said = (nodes: readonly Inline[]): string =>
  nodes
    .map((node) => {
      switch (node.kind) {
        case "text":
          return node.text;
        case "code":
          return `\`${node.text}\``;
        case "link":
          return `[${said(node.children)}](${node.href})`;
        case "picture":
          return `!${node.alt}!`;
        case "strong":
          return `*${said(node.children)}*`;
        case "em":
          return `/${said(node.children)}/`;
        case "del":
          return `-${said(node.children)}-`;
      }
    })
    .join("");

function shown(block: Block): string {
  switch (block.kind) {
    case "p":
      return said(block.children).trim();
    case "heading":
      return `${"#".repeat(block.level)} ${said(block.children).trim()}`;
    case "picture":
      return block.file === null ? `not shown: ${block.alt}` : `${block.file}: ${block.alt}`;
    case "code":
      return `code ${block.text}`;
    case "rule":
      return "rule";
    case "quote":
      return `> ${block.blocks.map(shown).join(" / ")}`;
    case "list":
      return block.items.map((item, at) => `${block.ordered ? `${block.start + at}.` : "-"}${item.done === null ? "" : item.done ? "[x]" : "[ ]"} ${item.blocks.map(shown).join(" / ")}`).join("; ");
    case "table":
      return [block.head, ...block.rows].map((row) => `|${row.map((cell) => said(cell).trim()).join("|")}|`).join(" ");
  }
}

const lines = (text: string, names?: string[]): string[] => parseReadme(text, names).blocks.map(shown);
const note = (text: string): boolean => parseReadme(text).html;

describe("hostile HTML: what the page shows, and the note", () => {
  const NOTE = true;
  it.each<[string, string[], boolean]>([
    ['Before.\n<script>alert("not run")</script> <b>bold</b> after.', ["Before. bold after."], NOTE],
    ["Before.\n\n<script>\nalert(1)\n</script>\n\nAfter.", ["Before.", "After."], NOTE],
    ["<script>alert(1)", ["alert(1)"], NOTE],
    ["<ScRiPt/x>alert(1)</sCrIpT > x", ["x"], NOTE],
    ["<img src=x onerror=alert(1)>words", ["words"], NOTE],
    ['<svg onload=alert(1)><path d="M0"/></svg>words', ["words"], NOTE],
    ['<iframe src="https://evil.example"></iframe>words', ["words"], NOTE],
    ["<style>body{display:none}</style>words", ["words"], NOTE],
    ['<div style="position:fixed;inset:0">over</div>', ["over"], NOTE],
    ['<base href="https://evil.example/">x', ["x"], NOTE],
    ['<meta http-equiv="refresh" content="0;url=https://evil.example">x', ["x"], NOTE],
    ['<form action="https://evil.example"><button>Send</button></form>', ["Send"], NOTE],
    ["<input autofocus onfocus=alert(1)>x", ["x"], NOTE],
    ['<x-y onclick="alert(1)">hi</x-y>', ["hi</x-y>"], NOTE],
    ["<details><summary>More</summary>\n\nInside **bold**\n\n</details>", ["More", "Inside *bold*"], NOTE],
    ['<a href="javascript:alert(1)">click</a>', ["click"], NOTE],
    ['<a href="https://example.com">site</a>', ["site"], NOTE],
    ['<p align="center"><img src="assets/x.png"></p>', [], NOTE],
    ["<h1>Title</h1>", ["Title"], NOTE],
    ["a <!-- hidden\nover lines --> b", ["a b"], NOTE],
    ["<xmp><script>alert(1)</script></xmp>", [], NOTE],
    ["<![CDATA[ <b>x</b> ]]>", ["<![CDATA[ x ]]>"], NOTE],
    ["<scr<script>ipt>alert(1)</script>", ["<scr"], NOTE],
    ["if a<b and c>d then", ["if ad then"], NOTE],
    ['<img src="x" onerror="alert(1)"', ['<img src="x" onerror="alert(1)"'], false],
    ["&lt;script&gt;alert(1)&lt;/script&gt;", ["&lt;script&gt;alert(1)&lt;/script&gt;"], false],
    ["`<script>`", ["`<script>`"], false],
    ["```html\n<script>alert(1)</script>\n```", ["code <script>alert(1)</script>"], false],
    ["<owner>/<name>", ["<owner>/<name>"], false],
    ["a < b", ["a < b"], false],
    ["<3", ["<3"], false],
    ["Vec<String>", ["Vec<String>"], false],
    ["<me@example.com>", ["<me@example.com>"], false],
  ])("%j", (text, blocks, html) => {
    // Two spaces where a tag stood are one on the page.
    expect(lines(text).map((line) => line.replace(/ +/g, " "))).toEqual(blocks);
    expect(note(text)).toBe(html);
  });

  it("keeps HTML in code inside a list, a quote and a code span of two backticks, and drops it beside them", () => {
    expect(lines("- a\n\n  ```\n  <b>x</b>\n  ```\n- <b>y</b>")).toEqual(["- a / code <b>x</b>; - y"]);
    expect(lines("> ```\n> <b>x</b>\n\n<b>y</b>")).toEqual(["> code <b>x</b>", "y"]);
    expect(lines("``<b>`</b>`` <i>z</i>")).toEqual(["`<b>`</b>` z"]);
    expect(lines("\\<b>x")).toEqual(["<b>x"]);
  });

  it("keeps the words of an HTML table apart, and a letter whose lower case is longer in its place", () => {
    expect(lines("<table><tr><td>a</td><td>b</td></tr></table>").map((line) => line.replace(/ +/g, " "))).toEqual(["a b"]);
    expect(lines("\u0130\u0130\u0130 <b>x</b> y")).toEqual(["\u0130\u0130\u0130 x y"]);
  });
});

describe("hostile links", () => {
  it.each<[string, string]>([
    ["[a](javascript:alert(1))", "a"],
    ["[a](JaVaScRiPt:alert(1))", "a"],
    ["[a](<javascript:alert(1)>)", "a"],
    ["[a](&#106;avascript:alert(1))", "a"],
    ["[a](java\tscript:alert(1))", "[a](java script:alert(1))"],
    ["[a](data:text/html,hi)", "a"],
    ["[a](vbscript:x)", "a"],
    ["[a](file:///etc/passwd)", "a"],
    ["[a](mailto:me@example.com)", "a"],
    ["[a](http://example.com/x)", "a"],
    ["[a](//example.com/x)", "a"],
    ["[a](https:\\\\x)", "a"],
    ["[a](/settings)", "a"],
    ["[a](docs/a.md)", "a"],
    ["[a](#install)", "a"],
    ["[a](../up)", "a"],
    ["[see](assets/chart.png)", "see"],
    ["[a](https://good.example@evil.example/x)", "a"],
    ["https://good.example@evil.example/x", "https://good.example@evil.example/x"],
    ["[a](https:///x)", "a"],
    ["[a][r]\n\n[r]: javascript:alert(1)", "a"],
    ["[https://good.example](https://evil.example/x)", "[https://evil.example/x](https://evil.example/x)"],
    ["[a](HTTPS://EXAMPLE.com/X)", "[a](https://example.com/X)"],
    ["[site](https://\u0430pple.com/x)", "[site](https://xn--pple-43d.com/x)"],
    ["[a [b](https://x.example/1) c](https://y.example/2)", "[a b c](https://y.example/2)"],
    ["<http://example.com>", "<http://example.com>"],
    ["<javascript:alert(1)>", "<javascript:alert(1)>"],
    ["[a](https://127.0.0.1:8421/api/v1/plugins)", "[a](https://127.0.0.1:8421/api/v1/plugins)"],
    ["[![CI](https://img.example/x.svg)](https://github.com/a/b)", "[CI](https://github.com/a/b)"],
  ])("%j", (text, line) => {
    expect(lines(text)).toEqual([line]);
    expect(note(text)).toBe(false);
  });

  it("takes an address of at most 2 000 characters, with no space, backslash, user name or password", () => {
    const long = `https://example.com/${"a".repeat(1_980)}`;
    expect(linkAddress(long)).toBe(long);
    expect(linkAddress(`${long}a`)).toBeNull();
    for (const bad of ["https://", "https:/x.example", "https:x.example", "https:// x.example", "https://x.example/a b", "https://x.example\\@y", "https://@evil.example", "https://:@evil.example", "https://%", " https://x.example", "https:?x"]) {
      expect(linkAddress(bad), bad).toBeNull();
    }
  });

  it.each<[string, boolean]>([
    ["https://good.example", true],
    ["http://good.example/login", true],
    ["see https://good.example now", true],
    ["(//good.example)", true],
    ["**https://**good.example", true],
    ["`https://good.example`", true],
    ["https://go\u200bod.example", true],
    ["good.example", true],
    ["good.example/login", true],
    ["192.168.0.1", true],
    ["evil.example", false],
    ["https://EVIL.example/other", false],
    ["config.yaml", false],
    ["1.2.0", false],
    ["the docs", false],
  ])("the words %j over evil.example: the real address stands in their place is %s", (words, replaced) => {
    const link = (parseReadme(`[${words}](https://evil.example/x)`).blocks[0] as { children: Inline[] }).children[0] as Extract<Inline, { kind: "link" }>;
    expect(link.href).toBe("https://evil.example/x");
    expect(plainText(link.children) === "https://evil.example/x").toBe(replaced);
  });
});

describe("hostile pictures", () => {
  it.each<[string, string]>([
    ["![Chart](assets/chart.png)", "assets/chart.png: Chart"],
    ["![Chart](./assets/chart.png)", "assets/chart.png: Chart"],
    ['![Chart](assets/chart.png "with title")', "assets/chart.png: Chart"],
    ["![Chart](<assets/chart.png>)", "assets/chart.png: Chart"],
    ["![Chart]( assets/chart.png )", "assets/chart.png: Chart"],
    ["![t](https://evil.example/p.png)", "not shown: t"],
    ["![t](http://evil.example/p.png)", "not shown: t"],
    ["![t](//evil.example/p.png)", "not shown: t"],
    ["![t](data:image/png;base64,AA)", "not shown: t"],
    ["![t](../secret.png)", "not shown: t"],
    ["![t](/etc/passwd)", "not shown: t"],
    ["![t](assets/../../x.png)", "not shown: t"],
    ["![t](assets/%2e%2e/x.png)", "not shown: t"],
    ["![t](assets/a/b.png)", "not shown: t"],
    ["![t](assets/_x.png)", "not shown: t"],
    ["![t](assets/x.svg)", "not shown: t"],
    ["![t](assets/x.gif)", "not shown: t"],
    ["![t](assets/x)", "not shown: t"],
    ["![t](assets/x.png?x=1)", "not shown: t"],
    ["![Chart](assets/Chart.PNG)", "not shown: Chart"],
    ["![t](/api/v1/plugins/assets/github/abc/page/other/x/assets/a.png)", "not shown: t"],
    ["![t][p]\n\n[p]: https://evil.example/pixel.png", "not shown: t"],
    ["![t][p]\n\n[p]: assets/chart.png", "assets/chart.png: t"],
    ["[![Chart](assets/chart.png)](https://example.com)", "[Chart](https://example.com/)"],
  ])("%j", (text, line) => {
    expect(lines(text)).toEqual([line]);
  });

  it("splits its paragraph and stays where the author put it, also inside bold words", () => {
    expect(lines("Before ![Chart](assets/chart.png) after.")).toEqual(["Before", "assets/chart.png: Chart", "after."]);
    expect(lines("a **b ![Chart](assets/chart.png) c** d")).toEqual(["a *b *", "assets/chart.png: Chart", "* c* d"]);
    expect(lines("- a\n\n  ![Chart](assets/chart.png)\n- b")).toEqual(["- a / assets/chart.png: Chart; - b"]);
  });

  it("is its alt words in a heading and in a table cell", () => {
    expect(lines("# ![Logo](assets/logo.png) Yahoo")).toEqual(["## Logo Yahoo"]);
    expect(lines("| ![Logo](assets/logo.png) |\n|---|")).toEqual(["|Logo|"]);
  });
});

describe("hostile shapes", () => {
  it("60 times > then words: 6 quotes, the rest letters", () => {
    expect(lines(`${">".repeat(60)} words`)).toEqual([`${"> ".repeat(6)}${">".repeat(54)} words`]);
  });

  it("fills a short row and cuts a long one to the header", () => {
    const table = parseReadme("| a | b |\n|---|---|\n| 1 |\n| 1 | 2 | 3 |").blocks[0];
    // The page fills the short row: a row keeps only the cells it has, or 4 000 rows of 2 000 columns would be 8 000 000.
    expect(table).toMatchObject({ kind: "table", head: { length: 2 }, rows: [{ length: 1 }, { length: 2 }] });
  });

  it("a cell holds words only", () => {
    expect(lines("| [x](javascript:alert(1)) ![p](https://evil.example/p.png) |\n|---|")).toEqual(["|x p|"]);
    expect(lines("| x<br>y |\n|---|")).toEqual(["|x y|"]);
    expect(note("| x<br>y |\n|---|")).toBe(true);
    expect(lines("| a \\| b |\n|---|")).toEqual(["|a | b|"]);
  });

  it("seven # are a paragraph; front matter never closed is a rule, then its words", () => {
    expect(lines("####### seven")).toEqual(["####### seven"]);
    expect(lines("---\nkind: page")).toEqual(["rule", "kind: page"]);
  });

  it("bold inside italic inside bold, more than 6 deep, is letters", () => {
    const deep = (nodes: readonly Inline[]): number => Math.max(0, ...nodes.map((node) => ("children" in node ? 1 + deep(node.children) : 0)));
    const block = parseReadme(`${"*_".repeat(50)}x${"_*".repeat(50)}`).blocks[0] as { children: Inline[] };
    expect(deep(block.children)).toBeLessThanOrEqual(6);
    expect(plainText(block.children)).toContain("x");
  });
});

it("no HTML is ever set: the drawing has text nodes only", () => {
  expect(drawing).not.toMatch(/dangerouslySetInnerHTML\s*=|innerHTML/);
});

describe("ordinary markdown", () => {
  it("reads every block and mark", () => {
    const text = [
      "Intro line one",
      "and two.",
      "",
      "# One",
      "Two\n---",
      "### Three ###",
      "- a",
      "  wrapped",
      "",
      "  second paragraph",
      "  1. nested",
      "- [x] done",
      "- [ ] open",
      "",
      "3. three",
      "4. four",
      "",
      "| l | c | r |",
      "|:--|:-:|--:|",
      "| 1 | `a` | **b** |",
      "",
      "> quoted",
      "goes on",
      "",
      "***",
      "```rust",
      "let x = 1;\tdone",
      "",
      "  kept",
      "```",
      "a **b** *c* __d__ _e_ ~~f~~ `g` snake_case_name 2*3*4 \\*no\\*",
    ].join("\n");
    expect(lines(text)).toEqual([
      "Intro line one and two.",
      "## One",
      "### Two",
      "#### Three",
      "- a wrapped / second paragraph / 1. nested; -[x] done; -[ ] open",
      "3. three; 4. four",
      "|l|c|r| |1|`a`|*b*|",
      "> quoted goes on",
      "rule",
      "code let x = 1;\tdone\n\n  kept",
      "a *b* /c/ *d* /e/ -f- `g` snake_case_name 2/3/4 *no*",
    ]);
    expect(parseReadme(text).blocks.find((block) => block.kind === "table")).toMatchObject({ align: ["start", "center", "end"] });
    expect(note(text)).toBe(false);
  });

  it("reads reference links, bare addresses and an address in angle brackets", () => {
    expect(lines('[Docs][d] and [d] and [Docs][]\n\n[d]: https://example.com/a "T"\n[docs]: <https://example.com/b>')).toEqual([
      "[Docs](https://example.com/a) and [d](https://example.com/a) and [Docs](https://example.com/b)",
    ]);
    expect(lines("See https://example.com/a_(b). Or (https://example.com/c), **https://example.com/d**.")).toEqual([
      "See [https://example.com/a_(b)](https://example.com/a_(b)). Or ([https://example.com/c](https://example.com/c)), *[https://example.com/d](https://example.com/d)*.",
    ]);
    expect(lines("<https://example.com/a>")).toEqual(["[https://example.com/a](https://example.com/a)"]);
    expect(lines("xhttps://example.com")).toEqual(["xhttps://example.com"]);
    expect(lines("[none][nowhere] [x]")).toEqual(["[none][nowhere] [x]"]);
  });

  it("a fence that is never closed runs to the end", () => {
    expect(lines("```\na\n\n# b")).toEqual(["code a\n\n# b"]);
  });

  it("a year or a dash inside a paragraph starts no list", () => {
    expect(lines("It started in\n2024. It grew.")).toEqual(["It started in 2024. It grew."]);
  });
});

describe("headings", () => {
  it("the highest is level 2, the others follow, at most level 4", () => {
    expect(lines("### a\n#### b\n##### c\n###### d")).toEqual(["## a", "### b", "#### c", "#### d"]);
    expect(lines("## a\n# b")).toEqual(["### a", "## b"]);
  });

  it("a first heading that only repeats a name of the plugin is not drawn, and does not count", () => {
    const names = ["yahoo-chart", "Yahoo chart"];
    expect(lines("# Yahoo  Chart\nText\n## Install\n### More", names)).toEqual(["Text", "## Install", "### More"]);
    expect(lines("yahoo-chart\n===\nText", names)).toEqual(["Text"]);
    expect(lines("# Install\n# Yahoo chart", names)).toEqual(["## Install", "## Yahoo chart"]);
    expect(lines("# Yahoo chart for you", names)).toEqual(["## Yahoo chart for you"]);
  });
});

describe("the length", () => {
  it("reads 8 000 characters, counted as the server counts them, and says when there were more", () => {
    expect(parseReadme("a".repeat(README_LIMIT)).cut).toBe(false);
    const cut = parseReadme("a".repeat(README_LIMIT + 1));
    expect(cut.cut).toBe(true);
    expect(plainText((cut.blocks[0] as { children: Inline[] }).children)).toHaveLength(README_LIMIT);
    expect(parseReadme("\u{1f600}".repeat(README_LIMIT)).cut).toBe(false);
    expect(plainText((parseReadme("\u{1f600}".repeat(README_LIMIT + 1)).blocks[0] as { children: Inline[] }).children)).toHaveLength(2 * README_LIMIT);
  });
});

/** `unit` again and again, to about 8 000 characters. */
const fill = (unit: string, size = README_LIMIT): string => unit.repeat(Math.ceil(size / unit.length)).slice(0, size);

/** The 32 inputs of the plan on #1154, section 4.7. */
const SLOW: [string, string][] = [
  ...["*", "**a ", "[", "![", "`", "`a``", "_a ", "*a_b", "<", "<a ", "<!--", "<script>", "[a](", "[[a]", "[a](b", "~a"].map((unit): [string, string] => [unit, fill(unit)]),
  ...["https://a", "\\", "[](", "[`", "[\\]", "[x[y](z)", "a_a_", "**_", "word "].map((unit): [string, string] => [unit, fill(unit)]),
  ["[a]( once, then (", `[a](${fill("(")}`],
  ["a list 200 levels deep", Array.from({ length: 200 }, (_, level) => `${"  ".repeat(level)}- a`).join("\n")],
  ["79 lines of 100 times >", Array.from({ length: 79 }, () => "> ".repeat(100).trim()).join("\n")],
  ["4 000 times |, then |-", `${fill("| ")}\n${fill("|-")}`],
  ["a table of 1 300 rows", `|1|2|\n|-|-|\n${"|1|2|\n".repeat(1_300)}`],
  ["1 600 items with an empty line after each", "- a\n\n".repeat(1_600)],
  ["words to 128 000 characters", fill("word ", 128_000)],
];

describe("the 32 slow inputs", () => {
  it("are 32", () => expect(SLOW).toHaveLength(32));

  // Both the text as the page reads it (cut) and the whole one: the parser is fast even when nothing was cut before it.
  it.each(SLOW)("%j is read in less than a second", (_name, text) => {
    const from = performance.now();
    parseReadme(text, ["yahoo-chart"]);
    readmeBlocks(text, ["yahoo-chart"]);
    expect(performance.now() - from).toBeLessThan(1_000);
  });
});

describe("other inputs that a careless pattern would read slowly", () => {
  it.each([" ", "- ", "- - ", "1. ", "#", "# #", "=", "~~~", "~~a ", "<a b=\"", "<a b='", "<script></scriptx ", "<svg/>", "`` ` ", "[a]: ", "[a]: b\n", "[a](<", "[a](b \"", "[a](b '", "[a](b (", "|", "a|\n-|\n", "> - ", "\t", "\\`", "*_~~", "***a** ", "https://(", "https://a)", "//", "a.", "&", "\u{1f600}*", "[a][b]", "<!doctype", "* * a\n", "  \n", "assets/", "![a](assets/a", "[](![", "[a](", "[](**<svg", "[1. "])(
    "%j",
    (unit) => {
      const text = fill(unit);
      const from = performance.now();
      parseReadme(text);
      parseReadme(`[a](${text}`);
      parseReadme(`${text}x`);
      expect(performance.now() - from).toBeLessThan(1_000);
    },
  );
});
