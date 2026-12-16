import { readFileSync } from "node:fs";
import { join } from "node:path";
import { VIEW_CAPS, VIEW_COMPONENTS, VIEW_CONTROLS, VIEW_TONES, controlsOf, isUrlKey, validateView } from "./viewSchema";

type Json = unknown;
interface Case {
  name: string;
  expect: string[];
  tree: Json;
}

/** The macros of the corpus, expanded as `tests/python/test_view_schema.py` expands them. */
function expand(value: Json): Json {
  if (Array.isArray(value)) {
    const out: Json[] = [];
    for (const item of value) {
      if (item !== null && typeof item === "object" && "$repeat" in item) {
        const { $repeat: count, item: inner } = item as { $repeat: number; item: Json };
        for (let index = 0; index < count; index += 1) out.push(expand(inner));
      } else out.push(expand(item));
    }
    return out;
  }
  if (value !== null && typeof value === "object") {
    const object = value as Record<string, Json>;
    if ("$text" in object) return (object.char as string).repeat(object.$text as number);
    if ("$deep" in object) {
      let leaf = expand(object.leaf);
      for (let index = 0; index < (object.$deep as number); index += 1) leaf = { t: "Stack", children: [leaf] };
      return leaf;
    }
    if ("$nest" in object) {
      let leaf = expand(object.leaf);
      for (let index = 0; index < (object.$nest as number); index += 1) leaf = [leaf];
      return leaf;
    }
    return Object.fromEntries(Object.entries(object).map(([key, inner]) => [key, expand(inner)]));
  }
  return value;
}

const rulesOf = (tree: Json) => [...new Set(validateView(tree).map((issue) => issue.rule))].sort();
// Read as text: the corpus holds a lone surrogate on purpose, which the bundler's JSON loader refuses.
const corpus = JSON.parse(readFileSync(join(__dirname, "viewSchema.corpus.json"), "utf8")) as { cases: Case[] };
const cases = corpus.cases;

describe("vth.view.v1: the shared corpus", () => {
  it.each(cases.map((one) => [one.name, one] as const))("%s", (_name, one) => {
    expect(rulesOf(expand(one.tree))).toEqual(one.expect);
  });

  it("holds valid and invalid trees, and every cap just under and just over", () => {
    expect(cases.filter((one) => one.expect.length === 0).length).toBeGreaterThan(30);
    expect(cases.filter((one) => one.expect.length > 0).length).toBeGreaterThan(80);
    const over = new Set(cases.flatMap((one) => one.expect));
    for (const cap of ["depth", "nodes", "string", "points", "series", "options", "rows", "columns", "tabs", "zones", "bytes"]) expect(over).toContain(cap);
  });
});

describe("vth.view.v1: the one schema", () => {
  it("is a byte-equal copy of vector_trading/extensions/vth-view.schema.json", () => {
    const here = readFileSync(join(__dirname, "vth-view.schema.json"));
    const source = readFileSync(join(__dirname, "../../../vector_trading/extensions/vth-view.schema.json"));
    expect(here.equals(source)).toBe(true);
  });

  it("has the closed set of 20 components, three controls and seven tones", () => {
    expect(VIEW_COMPONENTS).toHaveLength(20);
    expect(VIEW_CONTROLS).toEqual(["Button", "Select", "Toggle"]);
    expect(VIEW_TONES).toEqual(["default", "muted", "accent", "up", "down", "warn", "info"]);
    expect(VIEW_CAPS).toMatchObject({ depth: 12, nodes: 2000, string: 2000, points: 5000, series: 16, options: 40, rows: 1000, columns: 12, tabs: 16, zones: 8, bytes: 524288 });
  });

  it("refuses a URL word in a key and nothing that only resembles one", () => {
    for (const key of ["src", "href", "url", "style", "class", "imageSrc", "data-href", "formAction", "thumbnailURL"]) expect(isUrlKey(key)).toBe(true);
    for (const key of ["text", "label", "transactions", "currency", "values", "title"]) expect(isUrlKey(key)).toBe(false);
  });
});

describe("vth.view.v1: what a tree is checked as", () => {
  it("never throws on what a plugin may send", () => {
    const loop: Record<string, unknown> = { t: "Stack" };
    loop.children = [loop];
    for (const value of [undefined, () => 1, Symbol("x"), loop, 10n]) expect(() => validateView(value)).not.toThrow();
    expect(rulesOf(loop)).toEqual(["depth"]);
  });

  it("counts a non-finite number as no number", () => {
    expect(rulesOf({ t: "Metric", props: { label: "x", value: Number.POSITIVE_INFINITY } })).toEqual(["type"]);
  });

  it("names the place of each issue as a JSON pointer", () => {
    const issues = validateView({ t: "Stack", children: [{ t: "Text", props: { text: "x", href: "//x" } }] });
    expect(issues).toEqual([{ code: "INVALID", rule: "url-prop", path: "/children/0/props/href", message: expect.any(String) }]);
  });
});

describe("controlsOf", () => {
  it("gives each enabled control of a tree with what its event may carry", () => {
    const tree = {
      t: "Stack",
      children: [
        { t: "Button", key: "go", props: { label: "Go" } },
        { t: "Toggle", key: "live", props: { label: "Live", value: true } },
        { t: "Select", key: "by", props: { label: "By", value: "day", options: [{ value: "day", label: "Day" }, { value: "model", label: "Model" }] } },
        { t: "Button", key: "off", props: { label: "Off", disabled: true } },
      ],
    };
    expect(validateView(tree)).toEqual([]);
    expect(Object.fromEntries(controlsOf(tree))).toEqual({ go: { t: "Button" }, live: { t: "Toggle" }, by: { t: "Select", values: ["day", "model"] } });
  });
});
