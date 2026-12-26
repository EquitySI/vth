// What an agent writes, as blocks a view can draw: headings, paragraphs, lists, tables, code, quotes, pictures of the PC,
// charts and links to pages of the app. A subset of Markdown, as the web app reads it. Pure.
// The safety rules live here: no raw HTML (it stays text), no script, no `javascript:` link, no remote address (a link
// or a picture that is not of this app stays the words that were written). An answer can be long, broken or written to
// be slow: every step reads the text once, and nothing here throws.

/** The longest address of a view (Spec 16 section 13.2). */
const MAX_ADDRESS_CHARS = 8_000;

export type Span =
  | { kind: "text" | "code" | "strong"; text: string }
  | { kind: "link"; text: string; address: string };

/** A chart a reply carries as a fenced block of type `chart`: a small JSON of series. */
export interface ChartSpec {
  type: "line" | "bar" | "area";
  title: string;
  /** How a value is written: a plain number or a percent (the value is already in percent). */
  format: "number" | "percent";
  /** One label for each value of a bar chart; a line or area chart may give `start` and `stepDays` instead. */
  categories: string[];
  /** The first day of a line or area chart (an ISO date) and the days between two values. */
  start: string | null;
  stepDays: number;
  series: { name: string; values: (number | null)[] }[];
}

export type Block =
  | { kind: "p"; spans: Span[] }
  | { kind: "heading"; level: 1 | 2 | 3; spans: Span[] }
  | { kind: "quote"; spans: Span[] }
  | { kind: "ul" | "ol"; items: Span[][]; start: number }
  | { kind: "table"; head: string[]; rows: Span[][][]; numeric: boolean[] }
  | { kind: "code"; text: string; lang?: string }
  | { kind: "image"; id: string; alt: string; caption: string | null }
  | { kind: "chart"; chart: ChartSpec }
  | { kind: "links"; label: string; links: { text: string; address: string }[] };

/** An address of a page of this app: a path and its query string. Nothing that leaves the app (a scheme, `//host`,
 * a backslash a browser reads as a slash, a control character) may become a link or be sent as the page. */
export function isAppAddress(value: string): boolean {
  // A control character is found by its code: a literal cannot name one under the lint rules.
  const printable = (text: string) => [...text].every((char) => char.charCodeAt(0) > 31 && char.charCodeAt(0) !== 127);
  return value.length <= MAX_ADDRESS_CHARS && /^\/(?![/\\])[^\\]*$/.test(value) && printable(value);
}

/** A press of a link goes through the app's router: what the press does, or nothing where there is no router. */
export function openInApp(address: string, onOpen: ((address: string) => void) | undefined): (() => void) | undefined {
  return onOpen ? () => onOpen(address) : undefined;
}

/** Finds the next `mark` at or after a place that only moves forward, so all the searches of a line read it once. */
function finder(text: string, mark: string): (from: number) => number {
  let found = -2;
  return (from) => {
    if (found !== -1 && found < from) {
      found = text.indexOf(mark, from);
    }
    return found;
  };
}

/** The place of the next blank, for an address that must hold none. */
function blankFinder(text: string): (from: number) => number {
  const blank = /\s/g;
  let found = -1;
  return (from) => {
    if (found < from) {
      blank.lastIndex = from;
      found = blank.exec(text)?.index ?? text.length;
    }
    return found;
  };
}

/** The spans of a line: `[words](/address)`, `` `code` `` and `**strong**`; anything else is text. */
export function spansOf(text: string): Span[] {
  const spans: Span[] = [];
  let from = 0;
  const bracket = finder(text, "]");
  const paren = finder(text, ")");
  const tick = finder(text, "`");
  const star = finder(text, "*");
  const blank = blankFinder(text);
  const add = (span: Span, start: number, end: number) => {
    if (start > from) {
      spans.push({ kind: "text", text: text.slice(from, start) });
    }
    spans.push(span);
    from = end;
  };
  const marks = /[[`*]/g;
  for (let mark = marks.exec(text); mark !== null; mark = marks.exec(text)) {
    const at = mark.index;
    let end = 0;
    if (mark[0] === "[") {
      const close = bracket(at + 1);
      if (close > at + 1 && text[close + 1] === "(") {
        const last = paren(close + 2);
        if (last > close + 2 && blank(close + 2) > last) {
          end = last + 1;
          const address = text.slice(close + 2, last);
          // An address that leaves the app stays as the words that were written.
          if (isAppAddress(address)) {
            add({ kind: "link", text: text.slice(at + 1, close), address }, at, end);
          }
        }
      }
    } else if (mark[0] === "`") {
      const close = tick(at + 1);
      if (close > at + 1) {
        end = close + 1;
        add({ kind: "code", text: text.slice(at + 1, close) }, at, end);
      }
    } else if (text[at + 1] === "*") {
      const close = star(at + 2);
      if (close > at + 2 && text[close + 1] === "*") {
        end = close + 2;
        add({ kind: "strong", text: text.slice(at + 2, close) }, at, end);
      }
    }
    if (end > 0) {
      marks.lastIndex = end;
    }
  }
  if (from < text.length) {
    spans.push({ kind: "text", text: text.slice(from) });
  }
  return spans;
}

const NUMBER = /^(\d{1,9})\.\s+/;
const BULLET = /^[-*]\s+/;
const FIGURE = /^[+-]?[\d.,]+(\s?(%|bps|ms|s))?$/;
const RULE_CELL = /^:?-+:?$/;
const IMAGE = /^!\[([^\]]{0,500})\]\(img:([a-z0-9_-]{1,64})(?:\s+"([^"]{0,200})")?\)$/;
const LINK_ROW = /^([A-Za-z][A-Za-z ]{1,19}):\s+\[/;
const SEPARATORS = /^[\s,;|\u00b7\u2022-]*$/;
const MAX_SERIES = 8;
const MAX_POINTS = 600;
/** A line longer than this is several blocks, so one never has to be drawn whole. */
const MAX_LINE = 10_000;
const MAX_ITEMS = 100;
/** A table wider than this is no table a phone can draw: it is shown as it was written. */
const MAX_COLUMNS = 30;

const isRow = (line: string): boolean => line.length > 1 && line.startsWith("|") && line.endsWith("|");
const cells = (line: string): string[] => line.slice(1, -1).split("|").map((cell) => cell.trim());

/** The line under a table's head: `|---|:---:|`. */
function isRule(line: string): boolean {
  if (!line.includes("|") || !line.includes("-")) {
    return false;
  }
  const inner = line.slice(line.startsWith("|") ? 1 : 0, line.endsWith("|") ? -1 : undefined);
  return inner.split("|").every((cell) => RULE_CELL.test(cell.trim()));
}

function headingOf(line: string): Block | null {
  const level = /^#{1,6}(?=\s)/.exec(line)?.[0].length ?? 0;
  const words = line.slice(level).trim();
  if (level === 0 || words === "") {
    return null;
  }
  let end = words.length;
  while (end > 0 && words[end - 1] === "#") {
    end -= 1;
  }
  return { kind: "heading", level: Math.min(level, 3) as 1 | 2 | 3, spans: spansOf(words.slice(0, end).trimEnd() || words) };
}

/** The chart a fenced block of type `chart` holds, or null when it is not a chart this app draws: then it stays code. */
export function chartOf(text: string): ChartSpec | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof data !== "object" || data === null) {
    return null;
  }
  const spec = data as Record<string, unknown>;
  const type = spec.type;
  if (type !== "line" && type !== "bar" && type !== "area") {
    return null;
  }
  const raw = spec.series;
  if (!Array.isArray(raw) || raw.length === 0 || raw.length > MAX_SERIES) {
    return null;
  }
  const series: ChartSpec["series"] = [];
  for (const entry of raw as unknown[]) {
    const item = entry as { name?: unknown; values?: unknown } | null;
    const values = item?.values;
    if (typeof item?.name !== "string" || !Array.isArray(values) || values.length === 0 || values.length > MAX_POINTS) {
      return null;
    }
    if (!values.every((value) => value === null || (typeof value === "number" && Number.isFinite(value)))) {
      return null;
    }
    series.push({ name: item.name, values: values as (number | null)[] });
  }
  const categories = Array.isArray(spec.categories) ? (spec.categories as unknown[]).filter((item): item is string => typeof item === "string") : [];
  if (type === "bar" && (categories.length === 0 || series.some((item) => item.values.length !== categories.length || item.values.includes(null)))) {
    return null;
  }
  const start = typeof spec.start === "string" && Number.isFinite(Date.parse(spec.start)) ? spec.start : null;
  const step = spec.stepDays;
  return {
    type,
    title: typeof spec.title === "string" ? spec.title : "",
    format: spec.format === "percent" ? "percent" : "number",
    categories,
    start,
    stepDays: typeof step === "number" && step > 0 && step <= 366 ? step : 1,
    series,
  };
}

/** A line made only of links and the marks between them ("Open: a - b"): a group of links with its label. */
function linkRow(line: string): Block | null {
  const found = LINK_ROW.exec(line);
  if (!found) {
    return null;
  }
  const links: { text: string; address: string }[] = [];
  for (const span of spansOf(line.slice(found[0].length - 1))) {
    if (span.kind === "link") {
      links.push({ text: span.text, address: span.address });
    } else if (span.kind !== "text" || !SEPARATORS.test(span.text)) {
      return null;
    }
  }
  return links.length >= 2 ? { kind: "links", label: found[1] ?? "", links } : null;
}

/** A line in pieces of `MAX_LINE` at most, cut at a blank where there is one. */
function pieces(line: string): string[] {
  const parts: string[] = [];
  let rest = line;
  while (rest.length > MAX_LINE) {
    const blank = rest.lastIndexOf(" ", MAX_LINE);
    const cut = blank > MAX_LINE / 2 ? blank : MAX_LINE;
    parts.push(rest.slice(0, cut));
    rest = rest.slice(cut);
  }
  return [...parts, rest];
}

function* blocksOf(text: string): Generator<Block, undefined> {
  const lines = text.split("\n");
  const line = (at: number): string => (lines[at] ?? "").trim();
  let at = 0;
  while (at < lines.length) {
    const words = line(at);
    if (words === "") {
      at += 1;
      continue;
    }
    if (words.startsWith("```")) {
      const lang = words.slice(3).trim().toLowerCase();
      const first = at + 1;
      at = first;
      while (at < lines.length && !line(at).startsWith("```")) {
        at += 1;
      }
      const closed = at < lines.length;
      const body = lines.slice(first, at).join("\n");
      at += 1;
      if (lang === "chart") {
        // A chart is drawn once its JSON is whole: while it streams there is nothing to draw yet.
        const chart = closed ? chartOf(body) : null;
        if (chart) {
          yield { kind: "chart", chart };
        }
        if (chart || !closed) {
          continue;
        }
      }
      yield /^[a-z0-9+#_-]{1,20}$/.test(lang) ? { kind: "code", text: body, lang } : { kind: "code", text: body };
      continue;
    }
    if (words.startsWith("#")) {
      const heading = headingOf(words);
      if (heading) {
        yield heading;
        at += 1;
        continue;
      }
    }
    if (words.startsWith("![")) {
      const image = IMAGE.exec(words);
      if (image) {
        const caption = image[3] ?? null;
        yield { kind: "image", id: image[2] ?? "", alt: (image[1] ?? "").trim() || caption || "Image", caption };
        at += 1;
        continue;
      }
    }
    if (words.startsWith(">")) {
      const quoted: string[] = [];
      while (line(at).startsWith(">")) {
        quoted.push(line(at).slice(1).trim());
        at += 1;
      }
      for (const piece of pieces(quoted.join(" ").trim())) {
        yield { kind: "quote", spans: spansOf(piece) };
      }
      continue;
    }
    if (isRow(words) && isRule(line(at + 1))) {
      const first = at;
      const head = cells(words);
      at += 2;
      while (isRow(line(at))) {
        at += 1;
      }
      if (head.length > MAX_COLUMNS) {
        yield { kind: "code", text: lines.slice(first, at).join("\n") };
        continue;
      }
      const rows = lines.slice(first + 2, at).map((row) => cells(row.trim()));
      const numeric = head.map((_, column) => rows.length > 0 && rows.every((row) => FIGURE.test((row[column] ?? "").replaceAll("\u00a0", " "))));
      yield { kind: "table", head, rows: rows.map((row) => head.map((_, column) => spansOf(row[column] ?? ""))), numeric };
      continue;
    }
    const mark = BULLET.test(words) ? BULLET : NUMBER.test(words) ? NUMBER : null;
    if (mark) {
      const start = Number(NUMBER.exec(words)?.[1] ?? 1);
      const items: Span[][] = [];
      for (let found = mark.exec(words); found && items.length < MAX_ITEMS; found = mark.exec(line(at))) {
        items.push(spansOf(line(at).slice(found[0].length)));
        at += 1;
      }
      yield { kind: mark === BULLET ? "ul" : "ol", items, start };
      continue;
    }
    const links = linkRow(words);
    if (links) {
      yield links;
    } else {
      for (const piece of pieces(lines[at] ?? "")) {
        yield { kind: "p", spans: spansOf(piece) };
      }
    }
    at += 1;
  }
}

/** The whole reply. */
export function parseReply(text: string): Block[] {
  return [...blocksOf(text)];
}

/** About how much work a block is to draw; a short paragraph is 1. */
function weightOf(block: Block): number {
  const words = (spans: readonly Span[]) => 1 + spans.length / 5 + spans.reduce((sum, span) => sum + span.text.length, 0) / 200;
  switch (block.kind) {
    case "p":
    case "heading":
    case "quote":
      return words(block.spans);
    case "ul":
    case "ol":
      return block.items.reduce((sum, item) => sum + words(item), 0);
    case "table":
      return 2 + Math.min(block.rows.length, 8) * block.head.length;
    case "links":
      return 1 + Math.min(block.links.length, 4);
    default:
      return 5;
  }
}

/** The first blocks of a reply, up to about `budget`, and whether there are more: a very long answer is drawn in steps. */
export function firstBlocks(text: string, budget: number): { blocks: Block[]; more: boolean } {
  const blocks: Block[] = [];
  let left = budget;
  for (const block of blocksOf(text)) {
    if (left <= 0) {
      return { blocks, more: true };
    }
    blocks.push(block);
    left -= weightOf(block);
  }
  return { blocks, more: false };
}
