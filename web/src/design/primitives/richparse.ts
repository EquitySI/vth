// What a bot writes, as blocks a view can draw: headings, paragraphs, lists, tables, code, quotes, pictures of the app,
// charts and links to pages of the app. A subset of Markdown. Pure, so the React Native port reads a reply the same way.
// The safety rules live here: no raw HTML (it stays text), no script, no `javascript:` link, no remote address (a
// link or a picture that is not a page or a picture of this app stays the words that were written, address shown).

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

/** The pages of the app a link may open. An address with another first part is an unknown page: text, not a link. */
const PAGES = new Set([
  "alphas",
  "runs",
  "datasets",
  "strategies",
  "optimize",
  "profiles",
  "compare",
  "agents",
  "bots",
  "chat",
  "research",
  "live",
  "trading",
  "paper",
  "alerts",
  "connectors",
  "connections",
  "devices",
  "plugins",
  "settings",
  "jobs",
  "schedules",
]);

/** The page of the app an address names, or null: the first part of its path must be a page the app has. */
export function pageOf(address: string): string | null {
  const first = /^\/([a-z-]*)(?:[/?#]|$)/.exec(address)?.[1] ?? "";
  return first === "" ? null : PAGES.has(first) ? first : null;
}

/** An address a link may open: of this app, and a page it has. */
export function isKnownPage(address: string): boolean {
  return isAppAddress(address) && pageOf(address) !== null;
}

/** An address of a page of this app: a path and its query string. Nothing that leaves the app (a scheme, `//host`,
 * a backslash a browser reads as a slash, a control character) may become a link or be sent as the page. */
export function isAppAddress(value: string): boolean {
  // A control character is found by its code: a literal cannot name one under the lint rules.
  const printable = [...value].every((char) => char.charCodeAt(0) > 31 && char.charCodeAt(0) !== 127);
  return printable && value.length <= MAX_ADDRESS_CHARS && /^\/(?![/\\])[^\\]*$/.test(value);
}

const INLINE = /\[([^\]]+)\]\(([^)\s]+)\)|`([^`]+)`|\*\*([^*]+)\*\*/g;

export function spansOf(text: string): Span[] {
  const spans: Span[] = [];
  let plain = "";
  let from = 0;
  const flush = () => {
    if (plain !== "") {
      spans.push({ kind: "text", text: plain });
      plain = "";
    }
  };
  for (const found of text.matchAll(INLINE)) {
    const [whole, label, address, code, strong] = found;
    plain += text.slice(from, found.index);
    from = found.index + whole.length;
    if (label !== undefined && address !== undefined) {
      // An address that leaves the app, or names no page of it, stays as the words that were written.
      if (isKnownPage(address)) {
        flush();
        spans.push({ kind: "link", text: label, address });
      } else {
        plain += whole;
      }
    } else {
      flush();
      spans.push(code !== undefined ? { kind: "code", text: code } : { kind: "strong", text: strong ?? "" });
    }
  }
  plain += text.slice(from);
  flush();
  return spans;
}

const ROW = /^\s*\|(.*)\|\s*$/;
const RULE = /^\s*\|?(\s*:?-{2,}:?\s*\|)+\s*(:?-{2,}:?\s*)?$/;
const BULLET = /^\s*[-*]\s+(.*)$/;
const NUMBER = /^\s*(\d+)\.\s+(.*)$/;
const FIGURE = /^[+-]?[\d.,]+(\s?(%|bps|ms|s))?$/;

const cells = (line: string): string[] => (ROW.exec(line)?.[1] ?? "").split("|").map((cell) => cell.trim());

const HEADING = /^(#{1,3})\s+(.+?)\s*#*\s*$/;
const QUOTE = /^\s*>\s?(.*)$/;
const IMAGE = /^\s*!\[([^\]]*)\]\(img:([a-z0-9_-]{1,64})(?:\s+"([^"]{0,200})")?\)\s*$/;
const LINK_ROW = /^([A-Za-z][A-Za-z ]{1,19}):\s+(\[.+)$/;
const SEPARATORS = /^[\s,;|\u00b7\u2022-]*$/;
const MAX_SERIES = 8;
const MAX_POINTS = 600;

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
  const type = spec["type"];
  if (type !== "line" && type !== "bar" && type !== "area") {
    return null;
  }
  const raw = spec["series"];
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
  const categories = Array.isArray(spec["categories"]) ? (spec["categories"] as unknown[]).filter((item): item is string => typeof item === "string") : [];
  if (type === "bar" && (categories.length === 0 || series.some((item) => item.values.length !== categories.length || item.values.includes(null)))) {
    return null;
  }
  const start = typeof spec["start"] === "string" && Number.isFinite(Date.parse(spec["start"])) ? spec["start"] : null;
  const step = spec["stepDays"];
  return {
    type,
    title: typeof spec["title"] === "string" ? spec["title"] : "",
    format: spec["format"] === "percent" ? "percent" : "number",
    categories,
    start,
    stepDays: typeof step === "number" && step > 0 && step <= 366 ? step : 1,
    series,
  };
}

/** A line made only of links and the marks between them ("Open: a - b"): a group of links with its label. */
function linkRow(line: string): Extract<Block, { kind: "links" }> | null {
  const found = LINK_ROW.exec(line);
  if (!found) {
    return null;
  }
  const spans = spansOf(found[2] ?? "");
  const links: { text: string; address: string }[] = [];
  for (const span of spans) {
    if (span.kind === "link") {
      links.push({ text: span.text, address: span.address });
    } else if (span.kind !== "text" || !SEPARATORS.test(span.text)) {
      return null;
    }
  }
  return links.length >= 2 ? { kind: "links", label: found[1] ?? "", links } : null;
}

export function parseReply(text: string): Block[] {
  const lines = text.split("\n");
  const blocks: Block[] = [];
  let at = 0;
  while (at < lines.length) {
    const line = lines[at] ?? "";
    if (line.trim().startsWith("```")) {
      const lang = line.trim().slice(3).trim().toLowerCase();
      const body: string[] = [];
      at += 1;
      while (at < lines.length && !(lines[at] ?? "").trim().startsWith("```")) {
        body.push(lines[at] ?? "");
        at += 1;
      }
      const closed = at < lines.length;
      at += 1;
      if (lang === "chart") {
        // A chart is drawn once its JSON is whole: while it streams there is nothing to draw yet.
        const chart = closed ? chartOf(body.join("\n")) : null;
        if (chart) {
          blocks.push({ kind: "chart", chart });
          continue;
        }
        if (!closed) {
          continue;
        }
      }
      blocks.push(/^[a-z0-9+#_-]{1,20}$/.test(lang) ? { kind: "code", text: body.join("\n"), lang } : { kind: "code", text: body.join("\n") });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ kind: "heading", level: (heading[1] ?? "#").length as 1 | 2 | 3, spans: spansOf(heading[2] ?? "") });
      at += 1;
      continue;
    }
    const image = IMAGE.exec(line);
    if (image) {
      const caption = image[3] ?? null;
      blocks.push({ kind: "image", id: image[2] ?? "", alt: (image[1] ?? "").trim() || caption || "Image", caption });
      at += 1;
      continue;
    }
    if (QUOTE.test(line)) {
      const quoted: string[] = [];
      while (at < lines.length && QUOTE.test(lines[at] ?? "")) {
        quoted.push((QUOTE.exec(lines[at] ?? "")?.[1] ?? "").trim());
        at += 1;
      }
      blocks.push({ kind: "quote", spans: spansOf(quoted.join(" ").trim()) });
      continue;
    }
    if (ROW.test(line) && RULE.test(lines[at + 1] ?? "")) {
      const head = cells(line);
      const rows: string[][] = [];
      at += 2;
      while (at < lines.length && ROW.test(lines[at] ?? "")) {
        rows.push(cells(lines[at] ?? ""));
        at += 1;
      }
      const numeric = head.map((_, column) => rows.length > 0 && rows.every((row) => FIGURE.test((row[column] ?? "").replaceAll(" ", " "))));
      blocks.push({ kind: "table", head, rows: rows.map((row) => head.map((_, column) => spansOf(row[column] ?? ""))), numeric });
      continue;
    }
    const bullet = BULLET.exec(line);
    const number = NUMBER.exec(line);
    if (bullet || number) {
      const kind = bullet ? "ul" : "ol";
      const items: Span[][] = [];
      while (at < lines.length) {
        const next = (kind === "ul" ? BULLET : NUMBER).exec(lines[at] ?? "");
        if (!next) {
          break;
        }
        items.push(spansOf((kind === "ul" ? next[1] : next[2]) ?? ""));
        at += 1;
      }
      blocks.push({ kind, items, start: number ? Number(number[1]) : 1 });
      continue;
    }
    if (line.trim() !== "") {
      const row = linkRow(line.trim());
      blocks.push(row ?? { kind: "p", spans: spansOf(line) });
    }
    at += 1;
  }
  return blocks;
}
