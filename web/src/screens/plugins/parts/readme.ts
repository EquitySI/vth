// The parser of a plugin's README (FINAL-5112). The text comes from strangers, so this file gives a small tree and never
// HTML: `Readme.tsx` draws every word of it as a text node. What the rules keep out is kept out here: a link has an
// address only when `linkAddress` accepts it, a picture has a file only when it is one file of `assets/`, and an address
// or a file that is refused leaves its words. Raw HTML outside code is dropped for tidiness; a tag that slips through is
// letters. No pattern here can backtrack badly, and what costs the square of the length is bounded by README_LIMIT.

import { closes, codeCloser, dropHtml, fenceOf, finder, lower, runAt, tagAt, withoutMarkers } from "./readmeHtml";

export const README_LIMIT = 8_000;
/** How deep quotes and lists go into one another, and how deep bold, italic and struck text do; deeper marks are letters. */
const DEPTH = 6;
const ADDRESS_LIMIT = 2_000;
const LABEL_LIMIT = 300;

/** `file` is `assets/<file>`, or null when the README names anything else: such a picture is never shown. */
export interface ReadmePicture {
  kind: "picture";
  file: string | null;
  alt: string;
}

export type Inline =
  | { kind: "text" | "code"; text: string }
  | { kind: "strong" | "em" | "del"; children: Inline[] }
  | { kind: "link"; href: string; children: Inline[] }
  | ReadmePicture;

export type Align = "start" | "center" | "end";

export type Block =
  | { kind: "p"; children: Inline[] }
  | { kind: "heading"; level: number; children: Inline[] }
  | { kind: "list"; ordered: boolean; start: number; items: { done: boolean | null; blocks: Block[] }[] }
  | { kind: "table"; align: Align[]; head: Inline[][]; rows: Inline[][][] }
  | { kind: "quote"; blocks: Block[] }
  | { kind: "code"; text: string }
  | { kind: "rule" }
  | ReadmePicture;

export interface ReadmeTree {
  blocks: Block[];
  /** HTML was dropped. */
  html: boolean;
  /** The text was longer than README_LIMIT. */
  cut: boolean;
}

// ---- addresses ----

/** The address a link may open, normalised, or null: `https://` and a host as written, no user name or password, and an
 *  address the browser's `URL` reads. `URL` alone is not enough: it reads `https:///x` as `https://x/`. */
export function linkAddress(target: string): string | null {
  if (target.length > ADDRESS_LIMIT || !/^https:\/\/[^\s\\/?#@]+(?:[/?#][^\s\\]*)?$/i.test(target)) return null;
  try {
    const url = new URL(target);
    return url.protocol === "https:" && url.hostname !== "" && url.username === "" && url.password === "" ? url.href : null;
  } catch {
    return null;
  }
}

/** Endings of file names that are no top-level domain: `config.yaml` is no address, `setup.sh` may be one. */
const FILE_ENDINGS = new Set(["cfg", "css", "csv", "html", "ini", "ipynb", "jpeg", "jpg", "js", "json", "jsx", "lock", "png", "toml", "ts", "tsx", "txt", "webp", "xml", "yaml", "yml"]);

const hostOf = (authority: string): string | null => {
  try {
    return new URL(`https://${authority}`).hostname;
  } catch {
    return null;
  }
};

/** Whether the words of a link are, or hold, the address of another host than the one it opens. */
export function namesAnotherHost(words: string, href: string): boolean {
  const said = words.replace(/\p{Cf}/gu, "").trim();
  const claims = [...said.matchAll(/\/\/([^\s/?#\\()[\]]+)/g)].map((found) => found[1] ?? "");
  const bare = /^[\p{L}\p{N}_-]+(?:[.\u3002\uff0e\uff61][\p{L}\p{N}_-]+)+(?=$|[:/?#])/u.exec(said)?.[0];
  const ending = bare?.split(/[.\u3002\uff0e\uff61]/).pop() ?? "";
  if (bare !== undefined && !/\s/.test(said) && !FILE_ENDINGS.has(ending.toLowerCase()) && (/^\p{L}/u.test(ending) || /^\d+(?:\.\d+){3}$/.test(bare))) claims.push(bare);
  const host = new URL(href).hostname;
  return claims.some((claim) => hostOf(claim) !== host);
}

/** `assets/<file>` of a picture's target: one file of the folder, of the types the core serves. */
const pictureFile = (target: string): string | null => /^(?:\.\/)?(assets\/[A-Za-z0-9][A-Za-z0-9._-]*\.(?:png|jpg|jpeg|webp))$/.exec(target)?.[1] ?? null;

// ---- the words of a paragraph ----

interface Run {
  kind: "run";
  mark: "*" | "_" | "~";
  size: number;
  opens: boolean;
  closes: boolean;
}

/** What a reader hears of these words: a picture is its alt text. */
export const plainText = (nodes: readonly Inline[]): string =>
  nodes.map((node) => (node.kind === "picture" ? node.alt : "text" in node ? node.text : plainText(node.children))).join("");

function add(nodes: Inline[], node: Inline): void {
  const last = nodes[nodes.length - 1];
  if (node.kind === "text" && last?.kind === "text") nodes[nodes.length - 1] = { kind: "text", text: last.text + node.text };
  else if (node.kind !== "text" || node.text !== "") nodes.push(node);
}

/** The same words with each picture as its alt words and, with `links` false, each link as its words. */
function flat(nodes: readonly Inline[], links = true): Inline[] {
  const out: Inline[] = [];
  for (const node of nodes) {
    if (node.kind === "picture") add(out, { kind: "text", text: node.alt });
    else if ("text" in node) add(out, node);
    else if (node.kind === "link" && !links) for (const child of flat(node.children, links)) add(out, child);
    else add(out, { ...node, children: flat(node.children, links) });
  }
  return out;
}

const depthOf = (nodes: readonly Inline[]): number => nodes.reduce((deep, node) => ("children" in node ? Math.max(deep, 1 + depthOf(node.children)) : deep), 0);

/** Pairs the runs of `*`, `_` and `~~` as CommonMark does. Each open run holds the words after it until it is closed. */
function emphasis(parts: readonly (Inline | Run)[]): Inline[] {
  const stack: { mark: string; size: number; run: Run | null; nodes: Inline[] }[] = [{ mark: "", size: 0, run: null, nodes: [] }];
  const waiting: Record<Run["mark"], number> = { "*": 0, _: 0, "~": 0 };
  const top = () => stack[stack.length - 1]!.nodes;
  const giveUp = (from: number) => {
    const below = stack[from - 1]!.nodes;
    for (const open of stack.splice(from)) {
      waiting[open.run!.mark] -= 1;
      add(below, { kind: "text", text: open.mark.repeat(open.size) });
      for (const node of open.nodes) add(below, node);
    }
  };
  const pairs = (open: Run | null, run: Run) =>
    open?.mark === run.mark && (run.mark === "~" || !(open.closes || run.opens) || (open.size + run.size) % 3 !== 0 || (open.size % 3 === 0 && run.size % 3 === 0));
  for (const part of parts) {
    if (part.kind !== "run") {
      add(top(), part);
      continue;
    }
    let left = part.size;
    while (part.closes && left > 0 && waiting[part.mark] > 0) {
      let at = stack.length - 1;
      while (at > 0 && !pairs(stack[at]!.run, part)) at -= 1;
      if (at === 0) break;
      giveUp(at + 1);
      const open = stack[at]!;
      const used = open.size >= 2 && left >= 2 ? 2 : 1;
      const letters: Inline = { kind: "text", text: part.mark.repeat(used) };
      const nodes: Inline[] =
        depthOf(open.nodes) >= DEPTH ? flat([letters, ...open.nodes, letters]) : [{ kind: part.mark === "~" ? "del" : used === 2 ? "strong" : "em", children: open.nodes }];
      left -= used;
      open.size -= used;
      open.nodes = nodes;
      if (open.size === 0) {
        stack.pop();
        waiting[part.mark] -= 1;
        for (const node of nodes) add(top(), node);
      }
    }
    if (left > 0 && part.opens) {
      waiting[part.mark] += 1;
      stack.push({ mark: part.mark, size: left, run: part, nodes: [] });
    } else if (left > 0) {
      add(top(), { kind: "text", text: part.mark.repeat(left) });
    }
  }
  giveUp(1);
  return stack[0]!.nodes;
}

const SPACE = /^\s?$/;
const SIGN = /^[\p{P}\p{S}]$/u;

/** A run of marks and whether it can open or close: next to a word, and `_` never inside one. */
function markRun(text: string, at: number, size: number): Run {
  const mark = text[at] as Run["mark"];
  const before = /[\ud800-\udbff][\udc00-\udfff]$|[\s\S]$/.exec(text.slice(Math.max(0, at - 2), at))?.[0] ?? "";
  const code = text.codePointAt(at + size);
  const after = code === undefined ? "" : String.fromCodePoint(code);
  const left = !SPACE.test(after) && (!SIGN.test(after) || SPACE.test(before) || SIGN.test(before));
  const right = !SPACE.test(before) && (!SIGN.test(before) || SPACE.test(after) || SIGN.test(after));
  const inside = mark === "_" && left && right;
  return { kind: "run", mark, size, opens: left && (!inside || SIGN.test(before)), closes: right && (!inside || SIGN.test(after)) };
}

/** A bare address without the punctuation that ends the sentence around it. */
function trimAddress(address: string): string {
  let end = address.length;
  let open = 0;
  for (const char of address) open += char === "(" ? 1 : char === ")" ? -1 : 0;
  while (end > 0 && (/[?!.,:;*_~'"]/.test(address[end - 1]!) || (address[end - 1] === ")" && open < 0))) {
    if (address[end - 1] === ")") open += 1;
    end -= 1;
  }
  return address.slice(0, end);
}

/** For each `(` the `)` that balances it with no space between them, and for each place the next space (else the end):
 *  found once, so a text full of `](` that nothing closes is not read again for each. */
function brackets(text: string): { close: Map<number, number>; space: (at: number) => number } {
  const close = new Map<number, number>();
  const spaces: number[] = [];
  let open: number[] = [];
  for (const { 0: sign, index } of text.matchAll(/[()\s]/g)) {
    if (sign === "(") {
      open.push(index);
    } else if (sign === ")") {
      const from = open.pop();
      if (from !== undefined) close.set(from, index);
    } else {
      spaces.push(index);
      open = [];
    }
  }
  let next = 0;
  // The questions come in the order of the text.
  const space = (at: number) => {
    while (next < spaces.length && spaces[next]! < at) next += 1;
    return spaces[next] ?? text.length;
  };
  return { close, space };
}

/** `(target "title")` at `at`: the target as written, and where it ends. */
function targetAt(text: string, at: number, { close, space }: ReturnType<typeof brackets>): { to: string; end: number } | null {
  const skip = (from: number) => {
    let i = from;
    while (/\s/.test(text[i] ?? "")) i += 1;
    return i;
  };
  const from = skip(at + 1);
  const ANGLE = /<([^<>\n]*)>/y;
  ANGLE.lastIndex = from;
  const angle = ANGLE.exec(text)?.[1];
  // `( a)`: a space stands between the brackets, and the target ends at the next `)` or space.
  const plainEnd = close.get(at) ?? (from > at + 1 ? /[\s)]|$/.exec(text.slice(from, from + ADDRESS_LIMIT + 1))!.index + from : space(from));
  const i = angle === undefined ? plainEnd : ANGLE.lastIndex;
  const to = angle ?? text.slice(from, i);
  const after = skip(i);
  const TITLE = /"[^"]*"|'[^']*'|\([^()]*\)/y;
  TITLE.lastIndex = after;
  const end = after > i && TITLE.test(text) ? skip(TITLE.lastIndex) : after;
  return text[end] === ")" ? { to, end: end + 1 } : null;
}

const labelOf = (text: string): string => text.trim().replace(/\s+/g, " ").toLowerCase();

// ---- the blocks ----

const isBlank = (line: string): boolean => line.trim() === "";
const isRule = (line: string): boolean => /^(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$/.test(line);
const HEADING = /^(#{1,6})(?:[ \t]+(.*))?$/;
const DEFINITION = /^\[([^[\]]{1,300})\]:[ \t]*(?:<([^<>]*)>|([^\s<>]+))(?:[ \t]+(?:"[^"]*"|'[^']*'|\([^()]*\)))?[ \t]*$/;

const widthOf = (lead: string, from = 0): number => {
  let width = from;
  for (const char of lead) width += char === "\t" ? 4 - (width % 4) : 1;
  return width;
};
const indentOf = (line: string): number => widthOf(/^[ \t]*/.exec(line)?.[0] ?? "");

/** The line without `width` columns of its indent. */
function dedent(line: string, width: number): string {
  let at = 0;
  for (let column = 0; column < width && (line[at] === " " || line[at] === "\t"); at += 1) column += line[at] === "\t" ? 4 - (column % 4) : 1;
  return line.slice(at);
}

interface Item {
  /** `-`, `*`, `+`, `.` or `)`: another one starts another list. */
  type: string;
  number: number | null;
  /** The column its words start at: a line indented that far belongs to it. */
  offset: number;
  rest: string;
}

function itemOf(line: string): Item | null {
  const found = /^([ \t]*)([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*))?$/.exec(line);
  if (!found || isRule(line.trimStart())) return null;
  const [, lead = "", marker = "", gap = "", rest = ""] = found;
  const from = widthOf(lead) + marker.length;
  const wide = widthOf(gap, from) - from;
  return { type: marker.slice(-1), number: marker.length > 1 ? parseInt(marker, 10) : null, offset: from + (wide >= 1 && wide <= 4 ? wide : 1), rest };
}

/** The cells of a table's row: `\|` is a letter. */
function cellsOf(line: string): string[] {
  const row = line.trim();
  const cells = row
    .replace(/^\|/, "")
    .split(/(?<!\\)\|/)
    .map((cell) => cell.replaceAll("\\|", "|").trim());
  if (cells.length > 1 && cells[cells.length - 1] === "" && row.endsWith("|")) cells.pop();
  return cells;
}

function tableAt(lines: readonly string[], at: number): { head: string[]; align: Align[] } | null {
  const marks = lines[at + 1];
  if (marks === undefined || !lines[at]!.includes("|") || !/^[ \t|:-]*-[ \t|:-]*$/.test(marks)) return null;
  const under = cellsOf(marks);
  const head = cellsOf(lines[at]!);
  if (under.length !== head.length || !under.every((mark) => /^:?-+:?$/.test(mark))) return null;
  return { head, align: under.map((mark) => (mark.endsWith(":") ? (mark.startsWith(":") ? "center" : "end") : "start")) };
}

type Piece = ReadmePicture | Inline[];

/** A paragraph cut at its pictures, each where the author put it, also one inside bold or italic words. */
function pieces(nodes: readonly Inline[]): Piece[] {
  const out: Piece[] = [];
  const say = (node: Inline) => {
    const last = out[out.length - 1];
    if (Array.isArray(last)) last.push(node);
    else out.push([node]);
  };
  for (const node of nodes) {
    if (node.kind === "picture") out.push(node);
    else if ("text" in node || node.kind === "link") say(node);
    else for (const piece of pieces(node.children)) Array.isArray(piece) ? say({ ...node, children: piece }) : out.push(piece);
  }
  return out;
}

class Reader {
  html = false;
  readonly headings: Extract<Block, { kind: "heading" }>[] = [];
  /** The first pass finds these, for a link may stand before its reference; the second reads the words. */
  readonly references = new Map<string, string>();

  constructor(private readonly dry: boolean) {}

  private target(text: string, at: number, label: string, ends: ReturnType<typeof brackets>): { to: string; end: number } | null {
    const inline = text[at] === "(" ? targetAt(text, at, ends) : null;
    if (inline || this.references.size === 0) return inline;
    const NAME = /\[([^[\]]*)\]/y;
    NAME.lastIndex = at;
    const named = NAME.exec(text)?.[1];
    const name = named === undefined || named.trim() === "" ? label : named;
    const to = name.length > LABEL_LIMIT ? undefined : this.references.get(labelOf(name));
    return to === undefined ? null : { to, end: named === undefined ? at : NAME.lastIndex };
  }

  /** The link from these words, or the words alone when its target is not one a link may open. */
  private link(target: string, children: Inline[]): Inline[] {
    const href = linkAddress(target);
    if (href === null) return flat(children);
    const said = flat(children, false);
    return [{ kind: "link", href, children: isBlank(plainText(said)) || namesAnotherHost(plainText(said), href) ? [{ kind: "text", text: href }] : said }];
  }

  words(text: string): Inline[] {
    if (this.dry) return [];
    const parts: (Inline | Run)[] = [];
    const open: { part: number; from: number; image: boolean }[] = [];
    const say = (said: string) => parts.push({ kind: "text", text: said.replace(/[ \t\n]+/g, " ") });
    const low = lower(text);
    const find = finder(low);
    const codeEnd = codeCloser(text);
    const ends = brackets(text);
    let at = 0;
    while (at < text.length) {
      const SPECIAL = /[\\`*_~[\]<]|!\[|https:\/\//gi;
      SPECIAL.lastIndex = at;
      const found = SPECIAL.exec(text);
      if (!found) break;
      if (found.index > at) say(text.slice(at, found.index));
      at = found.index;
      const sign = found[0];
      let end = at + sign.length;
      if (sign === "\\") {
        const next = text[end] ?? "";
        const escaped = /[!-/:-@[-`{-~]/.test(next);
        say(escaped ? next : sign);
        if (escaped) end += 1;
      } else if (sign === "`") {
        const size = runAt(text, at);
        const close = codeEnd(at, size);
        end = close < 0 ? at + size : close + size;
        const code = text.slice(at + size, close).replaceAll("\n", " ");
        if (close < 0) say(text.slice(at, end));
        else parts.push({ kind: "code", text: /^ .*[^ ].* $/.test(code) ? code.slice(1, -1) : code });
      } else if (sign === "[" || sign === "![") {
        open.push({ part: parts.length, from: end, image: sign === "![" });
        say(sign);
      } else if (sign === "]") {
        const from = open.pop();
        const target = from ? this.target(text, end, text.slice(from.from, at), ends) : null;
        if (from && target) {
          const children = emphasis(parts.splice(from.part).slice(1));
          end = target.end;
          if (from.image) parts.push({ kind: "picture", file: pictureFile(target.to), alt: plainText(children).trim() });
          else for (const node of this.link(target.to, children)) parts.push(node);
        } else {
          say(sign);
        }
      } else if (sign === "<") {
        const ADDRESS = /<(https:\/\/[^\s<>]+)>/iy;
        ADDRESS.lastIndex = at;
        const address = ADDRESS.exec(text)?.[1];
        const tag = address === undefined ? tagAt(low, at, find) : null;
        if (address !== undefined) {
          end = ADDRESS.lastIndex;
          if (linkAddress(address) === null) say(text.slice(at, end));
          else for (const node of this.link(address, [{ kind: "text", text: address }])) parts.push(node);
        } else if (tag) {
          this.html = true;
          say(tag.to);
          end = tag.end;
        } else {
          say(sign);
        }
      } else if (/^[*_~]$/.test(sign)) {
        const size = runAt(text, at);
        end = at + size;
        if (sign === "~" && size !== 2) say(text.slice(at, end));
        else parts.push(markRun(text, at, size));
      } else {
        const ADDRESS = /https:\/\/[^\s<>[\]`"]*/iy;
        ADDRESS.lastIndex = at;
        const address = trimAddress(ADDRESS.exec(text)?.[0] ?? sign);
        const href = /[\p{L}\p{N}]$/u.test(text.slice(0, at).slice(-2)) ? null : linkAddress(address);
        end = at + Math.max(sign.length, address.length);
        if (href === null) say(text.slice(at, end));
        else parts.push({ kind: "link", href, children: [{ kind: "text", text: address }] });
      }
      at = end;
    }
    if (at < text.length) say(text.slice(at));
    return emphasis(parts);
  }

  /** Whether the line ends the paragraph above it. */
  private starts(lines: readonly string[], at: number, depth: number): boolean {
    const bare = lines[at]!.trimStart();
    if (fenceOf(bare) || isRule(bare) || HEADING.test(bare)) return true;
    if (depth >= DEPTH) return false;
    const item = itemOf(lines[at]!);
    return bare[0] === ">" || (item !== null && !isBlank(item.rest) && (item.number ?? 1) === 1);
  }

  private heading(level: number, text: string): Block[] {
    const children = flat(this.words(text));
    const block = { kind: "heading" as const, level, children };
    if (isBlank(plainText(children))) return [];
    this.headings.push(block);
    return [block];
  }

  private quote(lines: readonly string[], from: number, depth: number): { block: Block; next: number } {
    const inner: string[] = [];
    let fenced = false;
    let at = from;
    for (; at < lines.length; at += 1) {
      const bare = lines[at]!.trimStart();
      if (bare[0] === ">") inner.push(bare.slice(/^>[ \t]/.test(bare) ? 2 : 1));
      else if (bare === "" || fenced || isBlank(inner[inner.length - 1]!) || this.starts(lines, at, depth)) break;
      else inner.push(bare);
      fenced ||= fenceOf(withoutMarkers(inner[inner.length - 1]!)) !== null;
    }
    return { block: { kind: "quote", blocks: this.blocks(inner, depth + 1) }, next: at };
  }

  private list(lines: readonly string[], from: number, first: Item, depth: number): { block: Block; next: number } {
    const items: Extract<Block, { kind: "list" }>["items"] = [];
    let at = from;
    for (let item = itemOf(lines[at] ?? ""); item?.type === first.type; item = itemOf(lines[at] ?? "")) {
      const task = /^\[([ xX])\][ \t]+(?=\S)/.exec(item.rest);
      const body = [task ? item.rest.slice(task[0].length) : item.rest];
      let fenced = fenceOf(body[0]!) !== null;
      for (at += 1; at < lines.length; at += 1) {
        const line = lines[at]!;
        if (isBlank(line)) {
          let next = at;
          while (next < lines.length && isBlank(lines[next]!)) next += 1;
          const goesOn = next < lines.length && indentOf(lines[next]!) >= item.offset;
          if (!goesOn) {
            at = next;
            break;
          }
          for (; at < next; at += 1) body.push("");
          at -= 1;
        } else if (indentOf(line) >= item.offset) {
          body.push(dedent(line, item.offset));
          fenced ||= fenceOf(line.trimStart()) !== null;
        } else if (fenced || itemOf(line) || this.starts(lines, at, depth)) {
          break;
        } else {
          body.push(line.trimStart());
        }
      }
      items.push({ done: task ? task[1] !== " " : null, blocks: this.blocks(body, depth + 1) });
    }
    return { block: { kind: "list", ordered: first.number !== null, start: first.number ?? 1, items }, next: at };
  }

  blocks(lines: readonly string[], depth = 0): Block[] {
    const out: Block[] = [];
    let at = 0;
    while (at < lines.length) {
      const line = lines[at]!;
      const bare = line.trim();
      const fence = fenceOf(bare);
      const heading = HEADING.exec(bare);
      const item = depth < DEPTH ? itemOf(line) : null;
      const table = tableAt(lines, at);
      const reference = bare[0] === "[" ? DEFINITION.exec(bare) : null;
      at += 1;
      if (bare === "") continue;
      if (fence) {
        const code: string[] = [];
        for (; at < lines.length && !closes(lines[at]!, fence); at += 1) code.push(dedent(lines[at]!, indentOf(line)));
        at += 1;
        out.push({ kind: "code", text: code.join("\n") });
      } else if (isRule(bare)) {
        out.push({ kind: "rule" });
      } else if (heading) {
        out.push(...this.heading(heading[1]!.length, (heading[2] ?? "").replace(/(?:^|[ \t])#+$/, "")));
      } else if ((bare[0] === ">" && depth < DEPTH) || item) {
        const { block, next } = item ? this.list(lines, at - 1, item, depth) : this.quote(lines, at - 1, depth);
        out.push(block);
        at = next;
      } else if (table) {
        const rows: Inline[][][] = [];
        for (at += 1; at < lines.length && !isBlank(lines[at]!) && !this.starts(lines, at, depth); at += 1) {
          rows.push(cellsOf(lines[at]!).slice(0, table.head.length).map((cell) => flat(this.words(cell))));
        }
        out.push({ kind: "table", align: table.align, head: table.head.map((cell) => flat(this.words(cell))), rows });
      } else if (reference) {
        const label = labelOf(reference[1]!);
        if (!this.references.has(label)) this.references.set(label, reference[2] ?? reference[3] ?? "");
      } else {
        const text = [bare];
        let under: string | undefined;
        for (; at < lines.length && !isBlank(lines[at]!); at += 1) {
          under = /^[ \t]*(=|-)\1*[ \t]*$/.exec(lines[at]!)?.[1];
          if (under !== undefined || this.starts(lines, at, depth) || tableAt(lines, at)) break;
          text.push(lines[at]!.trim());
        }
        if (under !== undefined) {
          at += 1;
          out.push(...this.heading(under === "=" ? 1 : 2, text.join("\n")));
        } else {
          for (const piece of pieces(this.words(text.join("\n")))) {
            if (!Array.isArray(piece)) out.push(piece);
            else if (!isBlank(plainText(piece))) out.push({ kind: "p", children: piece });
          }
        }
      }
    }
    return out;
  }
}

/** The tree of a text of any length. `names` are those of the plugin: a first heading that only repeats one is not drawn,
 *  for the page has it above. The highest heading left is level 2, the others follow, at most level 4. */
export function readmeBlocks(source: string, names: readonly string[] = []): Pick<ReadmeTree, "blocks" | "html"> {
  const { text, html } = dropHtml(source.replaceAll("\r\n", "\n"));
  const lines = text.split("\n");
  const first = new Reader(true);
  first.blocks(lines);
  const reader = new Reader(false);
  for (const [label, target] of first.references) reader.references.set(label, target);
  let blocks = reader.blocks(lines);
  let headings = reader.headings;
  const title = headings[0];
  if (title && blocks.includes(title) && names.map(labelOf).includes(labelOf(plainText(title.children)))) {
    blocks = blocks.filter((block) => block !== title);
    headings = headings.slice(1);
  }
  const highest = Math.min(...headings.map((heading) => heading.level));
  for (const heading of headings) heading.level = Math.min(4, heading.level - highest + 2);
  return { blocks, html: html || reader.html };
}

/** The tree of at most README_LIMIT characters of a README. */
export function parseReadme(source: string, names: readonly string[] = []): ReadmeTree {
  let end = 0;
  for (let count = 0; count < README_LIMIT && end < source.length; count += 1) end += (source.codePointAt(end) ?? 0) > 0xffff ? 2 : 1;
  return { ...readmeBlocks(source.slice(0, end), names), cut: end < source.length };
}
