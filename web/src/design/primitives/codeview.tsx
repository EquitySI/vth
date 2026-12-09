import { Icon } from "./icons";
import css from "./codeview.module.css";

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

// Source code a person reads: line numbers, the colours of Python's own words, and a mark in the gutter
// on the lines that have a problem. It is not an editor: nothing here changes the text. It scrolls
// inside itself (sideways for a long line, up and down past `visibleLines`) and takes the keyboard focus
// so the scrolling works without a mouse.

export interface CodeMark {
  /** From 1. */
  line: number;
  severity: "error" | "warning";
  /** Read out with the line; the screen also lists it in words. */
  message: string;
}

export interface CodeViewProps {
  /** What the code is: "Source of mom_demo". */
  label: string;
  code: string;
  marks?: readonly CodeMark[] | undefined;
  /** Show this many lines, and scroll the rest inside the view. */
  visibleLines?: number | undefined;
  /** Be that tall even for a shorter text: the code area of an editor, not an excerpt. */
  fill?: boolean | undefined;
  /** A line drawn as chosen: the one a problem points to. */
  chosenLine?: number | undefined;
  /** The text is not Python (the lines of a log): no colours for words, only the line numbers. */
  plain?: boolean | undefined;
}

type Kind = "plain" | "comment" | "string" | "keyword" | "number" | "decorator";
interface Token {
  text: string;
  kind: Kind;
}

const KEYWORDS = new Set([
  "def",
  "return",
  "import",
  "from",
  "as",
  "if",
  "else",
  "elif",
  "for",
  "in",
  "and",
  "or",
  "not",
  "is",
  "lambda",
  "class",
  "pass",
  "with",
  "while",
  "try",
  "except",
  "raise",
  "yield",
  "True",
  "False",
  "None",
]);

const WORD = /#.*$|"""|"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?|@[A-Za-z_][\w.]*|\b[A-Za-z_]\w*\b|\b\d+(?:\.\d+)?\b/g;

/** One line in tokens. `inDoc` is whether the line starts inside a triple-quoted string. */
function tokenize(line: string, inDoc: boolean): { tokens: Token[]; inDoc: boolean } {
  if (inDoc) {
    const end = line.indexOf('"""');
    if (end === -1) {
      return { tokens: [{ text: line, kind: "string" }], inDoc: true };
    }
    const rest = tokenize(line.slice(end + 3), false);
    return { tokens: [{ text: line.slice(0, end + 3), kind: "string" }, ...rest.tokens], inDoc: rest.inDoc };
  }
  const tokens: Token[] = [];
  let at = 0;
  for (const match of line.matchAll(WORD)) {
    const start = match.index ?? 0;
    const text = match[0];
    if (start < at) {
      continue;
    }
    if (start > at) {
      tokens.push({ text: line.slice(at, start), kind: "plain" });
    }
    if (text === '"""') {
      const end = line.indexOf('"""', start + 3);
      const stop = end === -1 ? line.length : end + 3;
      tokens.push({ text: line.slice(start, stop), kind: "string" });
      at = stop;
      if (end === -1) {
        return { tokens, inDoc: true };
      }
      continue;
    }
    at = start + text.length;
    const kind: Kind = text.startsWith("#")
      ? "comment"
      : text.startsWith('"') || text.startsWith("'")
        ? "string"
        : text.startsWith("@")
          ? "decorator"
          : /^\d/.test(text)
            ? "number"
            : KEYWORDS.has(text)
              ? "keyword"
              : "plain";
    tokens.push({ text, kind });
  }
  if (at < line.length) {
    tokens.push({ text: line.slice(at), kind: "plain" });
  }
  return { tokens, inDoc: false };
}

/** The tokens of every line; a triple-quoted string carries from one line into the next. */
function tokenizeAll(shown: readonly string[], plain: boolean): Token[][] {
  const all: Token[][] = [];
  let inDoc = false;
  for (const text of shown) {
    if (plain) {
      all.push(text === "" ? [] : [{ text, kind: "plain" }]);
      continue;
    }
    const parsed = tokenize(text, inDoc);
    inDoc = parsed.inDoc;
    all.push(parsed.tokens);
  }
  return all;
}

export function CodeView({ label, code, marks = [], visibleLines, chosenLine, plain = false, fill = false }: CodeViewProps) {
  const height = visibleLines ? `calc(var(--font-size-sm) * var(--line-height-normal) * ${visibleLines} + var(--space-4))` : undefined;
  const lines = code.split("\n");
  // A file ends with a newline: the empty last line is not a line.
  const shown = lines.length > 1 && lines[lines.length - 1] === "" ? lines.slice(0, -1) : lines;
  const byLine = new Map<number, CodeMark>();
  for (const mark of marks) {
    const known = byLine.get(mark.line);
    if (!known || (known.severity === "warning" && mark.severity === "error")) {
      byLine.set(mark.line, mark);
    }
  }
  const tokens = tokenizeAll(shown, plain);
  return (
    <div
      className={css.view}
      role="region"
      aria-label={label}
      {...scrollable}
      style={height ? (fill ? { height } : { maxHeight: height }) : undefined}
    >
      <ol className={css.lines}>
        {shown.map((_text, index) => {
          const line = index + 1;
          const mark = byLine.get(line);
          const parts = tokens[index] ?? [];
          return (
            <li key={line} className={css.line} data-severity={mark?.severity} data-chosen={line === chosenLine || undefined}>
              <span className={css.number} aria-hidden="true">
                {line}
              </span>
              <span className={css.mark}>
                {mark ? (
                  <>
                    <Icon name={mark.severity === "error" ? "close" : "alert"} size={14} />
                    <span className={css.hidden}>{`${mark.severity === "error" ? "Error" : "Warning"} on line ${line}: ${mark.message}. `}</span>
                  </>
                ) : null}
              </span>
              <code className={css.code} dir="ltr" translate="no">
                {parts.length === 0 ? " " : parts.map((token, at) => (token.kind === "plain" ? token.text : <span key={at} data-kind={token.kind}>{token.text}</span>))}
              </code>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
