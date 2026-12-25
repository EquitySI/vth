// The raw HTML of a plugin's README (FINAL-5112), used only by `readme.ts`: it is dropped outside code, so this file also
// finds what is code, a fence or a span of backticks. Dropping is for tidiness and safety does not depend on it: a tag that
// slips through is a text node. Every search here moves forward through the text, so no input makes it slow.

const words = (text: string): Set<string> => new Set(text.split(" "));
/** Dropped with what they hold, once closed. */
const WITH_CONTENT = words("iframe math noscript object script style svg template");
/** Tags that stand between words: a space takes their place. */
const SPACED = words("address article aside blockquote br caption center dd details dialog div dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header hr legend li main menu nav ol option p pre section summary table tbody td tfoot th thead tr ul");
const ELEMENTS = new Set([
  ...WITH_CONTENT,
  ...SPACED,
  ...words("a abbr acronym applet area audio b base basefont bdi bdo bgsound big blink body button canvas cite code col colgroup data datalist del dfn dir em embed font frame frameset head hgroup html i image img input ins isindex kbd keygen label link listing map mark marquee meta meter nobr noembed noframes optgroup output param picture plaintext portal progress q rb rp rt rtc ruby s samp search select slot small source spacer span strike strong sub sup textarea time title track tt u var video wbr xmp"),
]);

type Find = (needle: string, from: number) => number;

/** `indexOf` that remembers a needle it did not find, so a text full of openers with no closer costs one pass. */
export function finder(text: string): Find {
  const none = new Map<string, number>();
  return (needle, from) => {
    if (from >= (none.get(needle) ?? Infinity)) return -1;
    const at = text.indexOf(needle, from);
    if (at < 0) none.set(needle, from);
    return at;
  };
}

/** ASCII only: `toLowerCase` can change the length of a text, and the positions must stay. */
export const lower = (text: string): string => text.replace(/[A-Z]+/g, (found) => found.toLowerCase());

/** The end of the raw HTML that starts at `at` in the lower-cased `low`, and what stands in its place; null when it is
 *  letters: a tag never closed, `a < b`, a placeholder such as `<owner>`. */
export function tagAt(low: string, at: number, find: Find): { end: number; to: string } | null {
  if (low.startsWith("<!--", at)) {
    const end = find("-->", at + 2);
    return end < 0 ? null : { end: end + 3, to: "" };
  }
  if (low.startsWith("<!doctype", at)) {
    const end = find(">", at);
    return end < 0 ? null : { end: end + 1, to: "" };
  }
  const NAME = /<(\/?)([a-z][a-z0-9-]*)(?=[\s/>])/y;
  NAME.lastIndex = at;
  const found = NAME.exec(low);
  const name = found?.[2] ?? "";
  let i = NAME.lastIndex;
  if (!found || (!ELEMENTS.has(name) && (found[1] === "/" || !/\s/.test(low[i] ?? "")))) return null;
  let attribute = false;
  for (let equals = false; ; ) {
    const char = low[i];
    if (char === undefined || char === "<" || (char === "\n" && low[i + 1] === "\n")) return null;
    if (char === ">") break;
    if (equals && (char === '"' || char === "'")) {
      i = find(char, i + 1);
      if (i < 0) return null;
      equals = false;
    } else if (char === "=") {
      equals = true;
    } else if (!/\s/.test(char)) {
      equals = false;
      attribute ||= /[a-z_:@]/.test(char);
    }
    i += 1;
  }
  if (!attribute && !ELEMENTS.has(name)) return null;
  const to = SPACED.has(name) ? " " : "";
  if (found[1] === "" && WITH_CONTENT.has(name) && !(low[i - 1] === "/" && (name === "svg" || name === "math"))) {
    for (let close = find(`</${name}`, i); close >= 0; close = find(`</${name}`, close + 1)) {
      if (!/[\s/>]/.test(low[close + name.length + 2] ?? "")) continue;
      const end = find(">", close);
      return { end: end < 0 ? i + 1 : end + 1, to };
    }
  }
  return { end: i + 1, to };
}

/** Where a code span that opens at `at` with `size` backticks closes: the next run of the same size, or -1. The
 *  questions come in the order of the text, so each run is looked at once. */
export function codeCloser(text: string): (at: number, size: number) => number {
  const runs = new Map<number, number[]>();
  for (const run of text.matchAll(/`+/g)) {
    const same = runs.get(run[0].length);
    if (same) same.push(run.index);
    else runs.set(run[0].length, [run.index]);
  }
  const next = new Map<number, number>();
  return (at, size) => {
    const same = runs.get(size) ?? [];
    let i = next.get(size) ?? 0;
    while (i < same.length && same[i]! < at + size) i += 1;
    next.set(size, i);
    return same[i] ?? -1;
  };
}

export const runAt = (text: string, at: number): number => {
  let end = at + 1;
  while (text[end] === text[at]) end += 1;
  return end - at;
};

interface Fence {
  mark: string;
  size: number;
}

/** The fence a line opens (its indent is gone already): backticks have no backtick after them. */
export function fenceOf(line: string): Fence | null {
  const found = /^(?:`{3,}(?=[^`]*$)|~{3,})/.exec(line)?.[0];
  return found === undefined ? null : { mark: found[0]!, size: found.length };
}

export const closes = (line: string, fence: Fence): boolean => {
  const found = /^(`{3,}|~{3,})[ \t]*$/.exec(line.trimStart())?.[1];
  return found !== undefined && found[0] === fence.mark && found.length >= fence.size;
};

/** A line without the marks of the quotes and lists it stands in. */
export function withoutMarkers(line: string): string {
  const MARKER = /[ \t>]*(?:(?:[-*+]|\d{1,9}[.)])[ \t])?/y;
  let at = 0;
  for (;;) {
    MARKER.lastIndex = at;
    MARKER.exec(line);
    if (MARKER.lastIndex <= at) return line.slice(at);
    at = MARKER.lastIndex;
  }
}

/** The text without its raw HTML. Code keeps every letter: a fence, and a code span inside one paragraph. */
export function dropHtml(text: string): { text: string; html: boolean } {
  const low = lower(text);
  const find = finder(low);
  const codeEnd = codeCloser(text);
  const lineEnd = (at: number) => {
    const end = text.indexOf("\n", at);
    return end < 0 ? text.length : end;
  };
  let out = "";
  let kept = 0;
  let blank = 0;
  let html = false;
  for (let at = 0, start = true; at < text.length; ) {
    if (start) {
      start = false;
      let end = lineEnd(at);
      const fence = fenceOf(withoutMarkers(text.slice(at, end)));
      if (fence) {
        const quoted = /^[ \t]*>/.test(text.slice(at, end));
        while (end < text.length) {
          const from = end + 1;
          const line = text.slice(from, lineEnd(from));
          if (quoted && !/^[ \t]*>/.test(line)) break;
          end = lineEnd(from);
          if (closes(line.replace(/^[ \t>]+/, ""), fence)) break;
        }
        at = end;
        continue;
      }
    }
    const SPECIAL = /[`<\\\n]/g;
    SPECIAL.lastIndex = at;
    const found = SPECIAL.exec(text);
    if (!found) break;
    at = found.index;
    if (found[0] === "\n") {
      at += 1;
      start = true;
    } else if (found[0] === "\\") {
      at += text[at + 1] === "\n" ? 1 : 2;
    } else if (found[0] === "`") {
      const size = runAt(text, at);
      if (blank <= at) {
        const BLANK = /\n[ \t]*\n/g;
        BLANK.lastIndex = at;
        blank = BLANK.exec(text)?.index ?? Infinity;
      }
      const end = codeEnd(at, size);
      at = end < 0 || end > blank ? at + size : end + size;
    } else {
      // `](<` opens the address of a link: it is read as one, and what is no address is letters.
      const tag = text.startsWith("](", at - 2) ? null : tagAt(low, at, find);
      if (tag) {
        html = true;
        out += text.slice(kept, at) + tag.to;
        kept = tag.end;
      }
      at = tag?.end ?? at + 1;
    }
  }
  return { text: out + text.slice(kept), html };
}
