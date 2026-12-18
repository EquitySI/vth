import type { GlossaryItem, TutorialBlock, TutorialCourse, TutorialLesson, TutorialProgress } from "./content/types";

// What the Tutorial works out from the course and the address: where the person is, which lessons are read, which
// words of a lesson open a definition, where a term is used and what a search finds. No state of its own.

/** `lesson=` that opens the glossary instead of a lesson. */
export const GLOSSARY = "glossary";

/** What the address says: `/tutorial?lesson=<id>&term=<id>&q=<text>`. An empty lesson is the first one. */
export interface TutorialAddress {
  lesson: string;
  term: string;
  q: string;
}

export function addressOf(query: URLSearchParams): TutorialAddress {
  return { lesson: query.get("lesson") ?? "", term: query.get("term") ?? "", q: query.get("q") ?? "" };
}

/** The address of a place in the Tutorial; `/tutorial` alone is the first lesson. */
export function hrefOf(address: Partial<TutorialAddress>): string {
  const query = new URLSearchParams();
  for (const key of ["lesson", "term", "q"] as const) {
    const value = address[key] ?? "";
    if (value !== "") {
      query.set(key, value);
    }
  }
  const text = query.toString();
  return text === "" ? "/tutorial" : `/tutorial?${text}`;
}

export type Page =
  | { kind: "lesson"; lesson: TutorialLesson; term: string }
  | { kind: "glossary"; term: string; q: string }
  | { kind: "search"; q: string };

/** The page the address asks for. The glossary filters itself by the search; any other page gives way to the results. */
export function viewOf(course: TutorialCourse, address: TutorialAddress): Page {
  if (address.lesson === GLOSSARY) {
    return { kind: "glossary", term: address.term, q: address.q.trim() };
  }
  if (address.q.trim() !== "") {
    return { kind: "search", q: address.q.trim() };
  }
  const lesson = course.lessons.find((one) => one.id === address.lesson) ?? course.lessons[0];
  if (!lesson) {
    throw new Error("The course has no lesson.");
  }
  return { kind: "lesson", lesson, term: address.term };
}

/** A lesson's name for the contents, where a long title has no room: what comes before the colon, or the title
 * without its last parenthesis. The header of the lesson has the whole title. */
export function shortTitle(title: string): string {
  const colon = title.indexOf(": ");
  if (colon >= 12) {
    return title.slice(0, colon);
  }
  const plain = title.replace(/\s*\([^)]*\)\s*$/, "");
  return plain.length >= 12 ? plain : title;
}

// ---- what is read

export const lessonIds = (course: TutorialCourse): string[] => course.lessons.map((lesson) => lesson.id);

/** The lessons marked as read, in the order of the lessons and without repeats; an id that is no lesson is dropped. */
export function normalized(progress: TutorialProgress, ids: readonly string[]): TutorialProgress {
  return { read: ids.filter((id) => progress.read.includes(id)) };
}

export function markRead(progress: TutorialProgress, ids: readonly string[], id: string, read: boolean): TutorialProgress {
  const without = progress.read.filter((one) => one !== id);
  return normalized({ read: read ? [...without, id] : without }, ids);
}

/** 0 to 100, whole numbers. */
export function percentRead(progress: TutorialProgress, ids: readonly string[]): number {
  return ids.length === 0 ? 0 : Math.round((normalized(progress, ids).read.length / ids.length) * 100);
}

/** The first lesson not read after this one, or null: where "Next lesson" leads. */
export function nextLesson(course: TutorialCourse, id: string): TutorialLesson | null {
  const at = course.lessons.findIndex((lesson) => lesson.id === id);
  return at === -1 ? null : (course.lessons[at + 1] ?? null);
}

// ---- the words of a lesson that open a definition

/** A run of a lesson's text: plain, or a word the glossary defines. */
export interface Part {
  text: string;
  term?: GlossaryItem | undefined;
}

/** Terms that are also everyday words: a lesson links them only where it lists them as key terms, never in a sentence. */
export const EVERYDAY: ReadonlySet<string> = new Set(["order", "fill", "bar", "position", "take", "join", "touch", "live", "spread", "halt", "causal", "exposure"]);

const escaped = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** One pattern for all the terms: the longest first, whole words only, a plural s allowed, any case. */
export function termPattern(glossary: readonly GlossaryItem[]): RegExp | null {
  const words = glossary
    .filter((item) => !EVERYDAY.has(item.id))
    .map((item) => item.term)
    .sort((a, b) => b.length - a.length)
    .map(escaped);
  return words.length === 0 ? null : new RegExp(`(?<![\\p{L}\\p{N}_-])(${words.join("|")})(?:s)?(?![\\p{L}\\p{N}_-])`, "giu");
}

/** `text` cut into plain runs and terms. A term is linked once in a lesson: `seen` holds the ones already linked. */
export function linkTerms(text: string, glossary: readonly GlossaryItem[], pattern: RegExp | null, seen: Set<string>): Part[] {
  if (pattern === null) {
    return [{ text }];
  }
  const byWord = new Map(glossary.map((item) => [item.term.toLowerCase(), item]));
  const parts: Part[] = [];
  let from = 0;
  for (const found of text.matchAll(pattern)) {
    const item = byWord.get((found[1] ?? "").toLowerCase());
    if (!item || seen.has(item.id)) {
      continue;
    }
    seen.add(item.id);
    const at = found.index ?? 0;
    const end = at + found[0].length;
    if (at > from) {
      parts.push({ text: text.slice(from, at) });
    }
    parts.push({ text: text.slice(at, end), term: item });
    from = end;
  }
  if (from < text.length) {
    parts.push({ text: text.slice(from) });
  }
  return parts.length === 0 ? [{ text }] : parts;
}

/** A block as it is drawn: the text of a paragraph or a bullet is cut into parts. */
export type DrawnBlock =
  | { kind: "paragraph"; parts: Part[] }
  | { kind: "bullets"; items: Part[][] }
  | { kind: "heading"; text: string; id: string }
  | Exclude<TutorialBlock, { kind: "paragraph" } | { kind: "bullets" } | { kind: "heading" }>;

/** The id of the n-th heading of a lesson: the anchor of its rail entry. */
export const headingId = (lesson: TutorialLesson, n: number) => `${lesson.id}-h${n}`;

export function drawn(lesson: TutorialLesson, glossary: readonly GlossaryItem[]): DrawnBlock[] {
  const pattern = termPattern(glossary);
  const seen = new Set<string>();
  let headings = 0;
  return lesson.blocks.map((block): DrawnBlock => {
    switch (block.kind) {
      case "paragraph":
        return { kind: "paragraph", parts: linkTerms(block.text, glossary, pattern, seen) };
      case "bullets":
        return { kind: "bullets", items: block.items.map((item) => linkTerms(item, glossary, pattern, seen)) };
      case "heading":
        headings += 1;
        return { kind: "heading", text: block.text, id: headingId(lesson, headings) };
      default:
        return block;
    }
  });
}

/** The lesson's headings: the "On this page" rail. */
export function outlineOf(lesson: TutorialLesson): { id: string; label: string }[] {
  const out: { id: string; label: string }[] = [];
  for (const block of lesson.blocks) {
    if (block.kind === "heading") {
      out.push({ id: headingId(lesson, out.length + 1), label: block.text });
    }
  }
  return out;
}

// ---- where a term is used

const slug = (text: string) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

/** For each term, the lessons (by number) that use it: it is a key term, it is listed in its key terms, or the
 * lesson's text links it. Numbers ascend. */
export function usedIn(course: TutorialCourse): Map<string, number[]> {
  const ids = new Set(course.glossary.map((item) => item.id));
  const used = new Map<string, number[]>(course.glossary.map((item) => [item.id, []]));
  for (const lesson of course.lessons) {
    const mine = new Set<string>(lesson.keyTerms.map(slug).filter((id) => ids.has(id)));
    for (const block of lesson.blocks) {
      if (block.kind === "terms") {
        for (const item of block.items) {
          if (ids.has(slug(item.term))) {
            mine.add(slug(item.term));
          }
        }
      }
    }
    for (const block of drawn(lesson, course.glossary)) {
      const runs = block.kind === "paragraph" ? [block.parts] : block.kind === "bullets" ? block.items : [];
      for (const part of runs.flat()) {
        if (part.term) {
          mine.add(part.term.id);
        }
      }
    }
    for (const id of mine) {
      used.get(id)?.push(lesson.order);
    }
  }
  return used;
}

// ---- the glossary

/** A to Z (and "#" for a term that starts with something else), with the terms under each, in order. */
export function lettersOf(glossary: readonly GlossaryItem[]): { letter: string; items: GlossaryItem[] }[] {
  const groups = new Map<string, GlossaryItem[]>();
  for (const item of glossary) {
    const first = item.term.charAt(0).toUpperCase();
    const letter = /[A-Z]/.test(first) ? first : "#";
    groups.set(letter, [...(groups.get(letter) ?? []), item]);
  }
  return [...groups.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([letter, items]) => ({ letter, items }));
}

export const ALPHABET: readonly string[] = Array.from({ length: 26 }, (_, i) => String.fromCharCode(65 + i));

// ---- search

/** A letter without its accent, in lower case: "Đồng" and "dong" are the same word to a search. */
function fold(text: string): string {
  return Array.from(text, (char) => {
    const plain = char === "đ" || char === "Đ" ? "d" : char.normalize("NFD").replace(/\p{M}+/gu, "");
    return plain.length === 1 ? plain.toLowerCase() : char.toLowerCase();
  }).join("");
}

export interface Run {
  text: string;
  hit: boolean;
}

/** `text` cut where `q` matches, whatever the case or accent. */
export function highlight(text: string, q: string): Run[] {
  const needle = fold(q.trim());
  if (needle === "") {
    return [{ text, hit: false }];
  }
  const hay = fold(text);
  if (hay.length !== text.length) {
    return [{ text, hit: false }];
  }
  const runs: Run[] = [];
  let from = 0;
  for (let at = hay.indexOf(needle); at !== -1; at = hay.indexOf(needle, from)) {
    if (at > from) {
      runs.push({ text: text.slice(from, at), hit: false });
    }
    runs.push({ text: text.slice(at, at + needle.length), hit: true });
    from = at + needle.length;
  }
  if (from < text.length) {
    runs.push({ text: text.slice(from), hit: false });
  }
  return runs.length === 0 ? [{ text, hit: false }] : runs;
}

export const matches = (text: string, q: string): boolean => fold(text).includes(fold(q.trim()));

export const MAX_HITS = 50;

export type Hit =
  | { kind: "term"; term: GlossaryItem }
  | { kind: "lesson"; lesson: TutorialLesson; section: string; snippet: string };

/** The words of a block that a search reads. Code is left out: it is not prose. */
function sentencesOf(block: TutorialBlock): string[] {
  switch (block.kind) {
    case "paragraph":
    case "heading":
      return [block.text];
    case "bullets":
      return block.items;
    case "callout":
      return [`${block.title}. ${block.text}`];
    case "table":
      return block.rows.map((row) => row.join(" - "));
    case "terms":
      return block.items.map((item) => `${item.term}: ${item.meaning}`);
    case "code":
      return block.title ? [block.title] : [];
  }
}

/** A line of the text around the match, about 140 characters, cut at words. */
export function snippetOf(text: string, q: string): string {
  const at = fold(text).indexOf(fold(q.trim()));
  if (at <= 60 || text.length <= 140) {
    return text.length <= 140 ? text : `${text.slice(0, 137).trimEnd()}...`;
  }
  const start = text.indexOf(" ", at - 50) + 1;
  const piece = text.slice(start, start + 140);
  return `...${piece.length < text.length - start ? `${piece.trimEnd()}...` : piece}`;
}

/** Terms first, then one hit per lesson section; never more than `MAX_HITS`. A mock: the port searches on the PC. */
export function search(course: TutorialCourse, q: string): { hits: Hit[]; total: number } {
  const text = q.trim();
  if (text === "") {
    return { hits: [], total: 0 };
  }
  const all: Hit[] = course.glossary
    .filter((item) => matches(item.term, text) || matches(item.meaning, text))
    .map((term) => ({ kind: "term", term }));
  for (const lesson of course.lessons) {
    if (matches(lesson.title, text) || matches(lesson.summary, text)) {
      all.push({ kind: "lesson", lesson, section: lesson.title, snippet: snippetOf(lesson.summary, text) });
    }
    let section = lesson.title;
    for (const block of lesson.blocks) {
      if (block.kind === "heading") {
        section = block.text;
      }
      const found = sentencesOf(block).find((sentence) => matches(sentence, text));
      if (found !== undefined) {
        all.push({ kind: "lesson", lesson, section, snippet: snippetOf(found, text) });
      }
    }
  }
  return { hits: all.slice(0, MAX_HITS), total: all.length };
}
