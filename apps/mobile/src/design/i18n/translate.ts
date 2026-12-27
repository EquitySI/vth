import type { Lang } from "./lang";
import { isOwn, unmarked } from "./own";
import { vi } from "./vi";

// The English text is the key. An entry whose key has holes is a pattern: `{}` takes any text, `{n}` only a
// number and `{d}` only a date, so "{n} of {n}" never splits a name such as "Chief of staff". In the Vietnamese, `{}` takes the holes
// in order and `{1}`, `{2}` take them by position. A hole is translated when it is in the catalog and kept as it
// is when it is data; what the computer sent is marked as such and never looked up (`own`). A hole never takes prose (it starts with "the ", or holds two sentences). What is not in the
// catalog stays English.

interface Pattern {
  match: RegExp;
  to: string;
  /** The longest literal part: a text that does not hold it cannot match. */
  anchor: string;
  weight: number;
}

const HOLE = /\{[nd]?\}/;
const PROSE = /^(a|an|the|this|its|all|every|each) |[a-z]{2}\. [A-Z]/;
const NUMBER = "[+\\-−]?\\d[\\d.,]*[%kKMB]?\\+?";
const DATE = "\\d{4}-\\d\\d-\\d\\d(?: \\d\\d:\\d\\d(?::\\d\\d)?)?(?: [A-Z]{2,4})?";

function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function compile(key: string, to: string): Pattern {
  const parts = key.split(/(\{[nd]?\})/);
  const source = parts.map((part) => (part === "{}" ? "([\\s\\S]+?)" : part === "{n}" ? `(${NUMBER})` : part === "{d}" ? `(${DATE})` : escape(part))).join("");
  const literals = parts.filter((part) => !HOLE.test(part));
  return {
    match: new RegExp(`^${source}$`),
    to,
    anchor: [...literals].sort((a, b) => b.length - a.length)[0] ?? "",
    weight: literals.join("").length,
  };
}

const exact = new Map<string, string>();
const patterns: Pattern[] = [];
for (const [key, to] of Object.entries(vi)) {
  // A pattern with holes at both ends and little between them ("{} and {}") would take any sentence: only
  // `t()` fills it.
  const loose = key.startsWith("{}") && key.endsWith("{}") && key.replace(/\{\}|[^A-Za-z]/g, "").length < 6;
  if (HOLE.test(key) && !loose) {
    patterns.push(compile(key, to));
  }
  exact.set(key, to);
}
// The pattern that says the most wins.
patterns.sort((a, b) => b.weight - a.weight);

const known = new Map<string, string | null>();
let trace: Set<string> | null = null;

/** For the completeness check: collect every text the translator produces from now on. */
export function traceTranslations(into: Set<string> | null): void {
  trace = into;
}

/** Put values into the holes of a translation (or of the English template). */
export function fill(template: string, values: readonly string[]): string {
  let next = 0;
  return template.replace(/\{([nd]|\d+)?\}/g, (_, which: string | undefined) =>
    values[which === undefined || which === "n" || which === "d" ? next++ : Number(which) - 1] ?? "",
  );
}

/** The Vietnamese of a text, or null when the catalog has none. */
function lookUp(core: string): string | null {
  const direct = exact.get(core);
  if (direct !== undefined) {
    return direct;
  }
  for (const pattern of patterns) {
    if (!core.includes(pattern.anchor)) {
      continue;
    }
    const found = pattern.match.exec(core);
    // A hole that reads like prose is not a name or an id: "Open {}" must not take "Open the chart. It ...".
    if (found && !found.slice(1).some((hole) => !isOwn(hole) && PROSE.test(hole))) {
      return fill(pattern.to, found.slice(1).map((hole) => translate(hole, "vi")));
    }
  }
  return null;
}

export function translate(text: string, lang: Lang): string {
  if (lang === "en") {
    return text;
  }
  const [, before = "", core = "", after = ""] = /^(\s*)([\s\S]*?)(\s*)$/.exec(text) ?? [];
  if (core === "") {
    return text;
  }
  if (isOwn(core)) {
    trace?.add(unmarked(core));
    return text;
  }
  let out = known.get(core);
  if (out === undefined) {
    // "11&nbsp;h ago" is the same words as "11 h ago".
    out = lookUp(core.replace(/\u00a0/g, " "));
    known.set(core, out);
  }
  if (out === null) {
    return text;
  }
  // Traced even when it reads the same ("Server"): the catalog has it.
  trace?.add(unmarked(out.replace(/\u00a0/g, " ")));
  return `${before}${out}${after}`;
}
