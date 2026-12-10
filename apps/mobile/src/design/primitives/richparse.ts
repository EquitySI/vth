// What a bot writes, as blocks a view can draw: paragraphs, lists, small tables, code and links to pages of the app.
// A subset of Markdown. Pure, so the React Native port reads a reply the same way.

/** The longest address of a view (Spec 16 section 13.2). */
const MAX_ADDRESS_CHARS = 8_000;

export type Span =
  | { kind: "text" | "code" | "strong"; text: string }
  | { kind: "link"; text: string; address: string };

export type Block =
  | { kind: "p"; spans: Span[] }
  | { kind: "ul" | "ol"; items: Span[][]; start: number }
  | { kind: "table"; head: string[]; rows: Span[][][]; numeric: boolean[] }
  | { kind: "code"; text: string };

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
      // An address that leaves the app stays as the words that were written.
      if (isAppAddress(address)) {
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

export function parseReply(text: string): Block[] {
  const lines = text.split("\n");
  const blocks: Block[] = [];
  let at = 0;
  while (at < lines.length) {
    const line = lines[at] ?? "";
    if (line.trim().startsWith("```")) {
      const body: string[] = [];
      at += 1;
      while (at < lines.length && !(lines[at] ?? "").trim().startsWith("```")) {
        body.push(lines[at] ?? "");
        at += 1;
      }
      blocks.push({ kind: "code", text: body.join("\n") });
      at += 1;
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
      blocks.push({ kind: "p", spans: spansOf(line) });
    }
    at += 1;
  }
  return blocks;
}
