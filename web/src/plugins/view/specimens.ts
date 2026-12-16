/** Trees of `vth.view.v1` for the tests of the renderer and the network harness of the view (Spec 41 section 8.8): one
 *  tree per component with every prop it takes, and two ways to turn every string a plugin chooses into a hostile one.
 *  Plain data, no DOM: the browser harness (`e2e/plugins-worker-network.spec.ts`) bundles it as it is. */

const times = (count: number) => Array.from({ length: count }, (_, index) => new Date(Date.UTC(2026, 11, 16, 9, index)).toISOString().replace(".000Z", "Z"));
const wave = (count: number, phase = 0) => Array.from({ length: count }, (_, index) => Math.round((50 + 30 * Math.sin(index / 5 + phase)) * 100) / 100);

export interface Specimen {
  name: string;
  tree: Record<string, unknown>;
}

const fmt = { as: "number", decimals: 1, unit: "ms" };

/** One tree per component of the 20, each with every prop it takes. */
export const SPECIMENS: readonly Specimen[] = [
  { name: "Stack", tree: { t: "Stack", key: "stack", props: { gap: 2, align: "start" }, children: [{ t: "Text", props: { text: "one" } }, { t: "Text", props: { text: "two" } }] } },
  {
    name: "Row",
    tree: { t: "Row", props: { gap: 4, align: "baseline", justify: "between", wrap: true }, children: [{ t: "Badge", props: { text: "left", tone: "info" } }, { t: "Badge", props: { text: "right" } }] },
  },
  { name: "Grid", tree: { t: "Grid", props: { columns: 3, gap: 1 }, children: [{ t: "Text", props: { text: "a" } }, { t: "Text", props: { text: "b" } }, { t: "Text", props: { text: "c" } }] } },
  {
    name: "Tabs",
    tree: {
      t: "Tabs",
      props: { tabs: [{ key: "first", title: "First tab" }, { key: "second", title: "Second tab" }], initial: "second" },
      children: [{ t: "Text", props: { text: "first panel" } }, { t: "Text", props: { text: "second panel" } }],
    },
  },
  { name: "Text", tree: { t: "Text", props: { text: "A line of text", tone: "up", size: "sm", weight: "bold", mono: true } } },
  { name: "Heading", tree: { t: "Heading", props: { text: "A heading", level: 1 } } },
  { name: "Badge", tree: { t: "Badge", props: { text: "A badge", tone: "accent" } } },
  { name: "Alert", tree: { t: "Alert", props: { text: "The words of an alert", title: "An alert", tone: "warn" } } },
  {
    name: "Metric",
    tree: {
      t: "Metric",
      props: { label: "CPU", value: 42.5, format: { as: "percent", decimals: 1 }, delta: -1.25, deltaFormat: { as: "percent" }, tone: "down", note: "four cores", asOf: "2026-12-16T09:30:00Z" },
    },
  },
  {
    name: "Table",
    tree: {
      t: "Table",
      props: {
        columns: [
          { key: "name", title: "Name" },
          { key: "change", title: "Change", align: "end", format: { as: "percent", decimals: 2 }, tone: "sign" },
          { key: "size", title: "Size", align: "end", format: { as: "bytes" } },
        ],
        rows: [
          { name: "first row", change: 1.5, size: 2048 },
          { name: "second row", change: -0.5, size: null },
          { name: "third row", change: 0, size: 10 },
        ],
        caption: "A table",
        sort: { key: "change", dir: "desc" },
        asOf: "2026-12-16T09:30:00Z",
      },
    },
  },
  { name: "Progress", tree: { t: "Progress", props: { label: "Disk", value: 70, max: 100, format: { as: "percent" }, tone: "warn", note: "of the volume" } } },
  {
    name: "Gauge",
    tree: { t: "Gauge", props: { label: "Memory", value: 61, min: 0, max: 100, format: fmt, zones: [{ to: 60, tone: "up" }, { to: 85, tone: "warn" }, { to: 100, tone: "down" }] } },
  },
  {
    name: "LineChart",
    tree: {
      t: "LineChart",
      props: {
        title: "A line chart",
        times: times(30),
        series: [{ name: "first series", values: wave(30), tone: "accent" }, { name: "second series", values: wave(30, 1).map((value, index) => (index === 4 ? null : value)) }],
        format: fmt,
        yMin: 0,
        yMax: 100,
        height: "sm",
      },
    },
  },
  {
    name: "BarChart",
    tree: {
      t: "BarChart",
      props: {
        title: "A bar chart",
        categories: ["north", "south", "east"],
        series: [{ name: "this year", values: [3, 5, 2], tone: "up" }, { name: "last year", values: [2, 4, 4] }],
        stacked: true,
        horizontal: false,
        format: { as: "money", currency: "USD" },
        height: "md",
      },
    },
  },
  {
    name: "AreaChart",
    tree: { t: "AreaChart", props: { title: "An area chart", times: times(20), series: [{ name: "area series", values: wave(20) }], stacked: true, format: { as: "bytes" }, height: "lg" } },
  },
  {
    name: "CandleChart",
    tree: {
      t: "CandleChart",
      props: {
        times: times(12),
        open: wave(12),
        high: wave(12).map((value) => value + 5),
        low: wave(12).map((value) => value - 5),
        close: wave(12, 0.3),
        volume: wave(12).map((value) => value * 100),
        format: { as: "number", decimals: 2 },
        height: "md",
      },
    },
  },
  { name: "Sparkline", tree: { t: "Sparkline", props: { label: "A sparkline", values: wave(40), tone: "info", format: { as: "duration" } } } },
  { name: "Button", tree: { t: "Button", key: "press", props: { label: "Press me", tone: "accent", disabled: false, busy: false } } },
  {
    name: "Select",
    tree: { t: "Select", key: "choose", props: { label: "Choose one", options: [{ value: "one", label: "One" }, { value: "two", label: "Two" }], value: "two", disabled: false } },
  },
  { name: "Toggle", tree: { t: "Toggle", key: "switch", props: { label: "Turn it on", value: true, disabled: false } } },
];

/** Every component in one tree: what the harness draws in one page. */
export const ALL_COMPONENTS = { t: "Stack", props: { gap: 3 }, children: SPECIMENS.map((specimen) => specimen.tree) };

/** The props of a component whose strings are free text (drawn as a text node only). */
const TEXT_PROPS = new Set(["text", "title", "label", "note", "message", "caption"]);

type Rename = (text: string) => string;

/** The tree with every string a plugin chooses renamed: free text by `text` (a label, a title, a note, a message, a
 *  caption, a series name, a category, a cell, an option's or a tab's name, a unit) and every identifier by `id` (a node
 *  key, a tab key, a column key, a row key, a sort key, an option's value, a Select's value). A string of a closed list
 *  (a tone, a format, a time) stays: it is not the plugin's word. The same string is renamed the same way each time,
 *  so a Select's value still names one of its options and a row still has the keys of the columns. */
export function leakTree(tree: unknown, text: Rename, id: Rename): unknown {
  const texts = new Map<string, string>();
  const ids = new Map<string, string>();
  const asText = (value: unknown) => (typeof value === "string" ? texts.get(value) ?? (texts.set(value, text(value)), texts.get(value)) : value);
  const asId = (value: unknown) => (typeof value === "string" ? ids.get(value) ?? (ids.set(value, id(value)), ids.get(value)) : value);
  const record = (value: unknown): Record<string, unknown> => (typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {});
  const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
  const format = (value: unknown) => {
    const found = record(value);
    return found.unit === undefined ? found : { ...found, unit: String(asText(found.unit)).slice(0, 12) };
  };
  const props = (t: string, given: Record<string, unknown>) => {
    const out: Record<string, unknown> = {};
    for (const [name, value] of Object.entries(given)) {
      if (TEXT_PROPS.has(name)) out[name] = asText(value);
      else if (name === "initial" || (name === "value" && t === "Select")) out[name] = asId(value);
      else if (name === "format" || name === "deltaFormat") out[name] = format(value);
      else if (name === "tabs") out[name] = list(value).map((tab) => ({ key: asId(record(tab).key), title: asText(record(tab).title) }));
      else if (name === "columns" && t === "Table") out[name] = list(value).map((column) => ({ ...record(column), key: asId(record(column).key), title: asText(record(column).title), ...(record(column).format ? { format: format(record(column).format) } : {}) }));
      else if (name === "rows") out[name] = list(value).map((row) => Object.fromEntries(Object.entries(record(row)).map(([key, cell]) => [asId(key) as string, asText(cell)])));
      else if (name === "sort") out[name] = { ...record(value), key: asId(record(value).key) };
      else if (name === "options") out[name] = list(value).map((option) => ({ value: asId(record(option).value), label: asText(record(option).label) }));
      else if (name === "series") out[name] = list(value).map((series) => ({ ...record(series), name: asText(record(series).name) }));
      else if (name === "categories") out[name] = list(value).map(asText);
      else out[name] = value;
    }
    return out;
  };
  const node = (given: unknown): unknown => {
    const found = record(given);
    const t = String(found.t);
    return {
      t,
      ...(found.key === undefined ? {} : { key: asId(found.key) }),
      ...(found.props === undefined ? {} : { props: props(t, record(found.props)) }),
      ...(found.children === undefined ? {} : { children: list(found.children).map(node) }),
    };
  };
  return node(tree);
}

/** The tree with every string and every key of every object renamed by `rename` (the n-th one it meets), except the
 *  node's `t`, `props` and `children` and the component's name: what a plugin that ignores the schema could send. The
 *  validator refuses it; the renderer, which does not trust a tree, must draw it as text or not at all. */
export function everyStringAndKey(tree: unknown, rename: (index: number) => string): unknown {
  let count = 0;
  const next = () => rename(count++);
  const walk = (value: unknown, structural: boolean): unknown => {
    if (typeof value === "string") return next();
    if (Array.isArray(value)) return value.map((item) => walk(item, false));
    if (typeof value !== "object" || value === null) return value;
    const out: Record<string, unknown> = {};
    for (const [key, inner] of Object.entries(value)) {
      if (structural && key === "t") out.t = inner;
      else if (structural && key === "children") out.children = Array.isArray(inner) ? inner.map((child) => walk(child, true)) : walk(inner, false);
      else if (structural && key === "props") {
        // Every prop keeps its name once (so the component still finds it) and is there again under a hostile name.
        const given = walk(inner, false) as Record<string, unknown>;
        const original = typeof inner === "object" && inner !== null ? Object.keys(inner) : [];
        const renamed = Object.values(given);
        out.props = { ...Object.fromEntries(original.map((name, index) => [name, renamed[index]])), ...given };
      } else out[structural ? key : next()] = walk(inner, false);
    }
    return out;
  };
  return walk(tree, true);
}
