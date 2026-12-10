import { ScrollView, Text as NativeText, View } from "react-native";
import { MONO, TABULAR, mixColors, size as scale, useColors } from "./theme";
import { Icon } from "./icons";
import { InkContext } from "./theme";
import { space } from "../tokens/tokens";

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
  const colors = useColors();
  const line = scale.sm * 1.45;
  const height = visibleLines ? line * visibleLines + space[4] : undefined;
  const lines = code.split("\n");
  const shown = lines.length > 1 && lines[lines.length - 1] === "" ? lines.slice(0, -1) : lines;
  const byLine = new Map<number, CodeMark>();
  for (const mark of marks) {
    const known = byLine.get(mark.line);
    if (!known || (known.severity === "warning" && mark.severity === "error")) {
      byLine.set(mark.line, mark);
    }
  }
  const tokens = tokenizeAll(shown, plain);
  const kindColor: Record<Kind, string> = {
    plain: colors.text.default,
    comment: colors.text.muted,
    string: colors.status.success,
    keyword: colors.chart.s4,
    number: colors.status.warning,
    decorator: colors.status.info,
  };
  return (
    <View
      accessibilityRole="summary"
      accessibilityLabel={label}
      style={{ backgroundColor: colors.bg.raised, borderColor: colors.border.default, borderRadius: 6, borderWidth: 1, height: fill ? height : undefined, maxHeight: fill ? undefined : height, minWidth: 0 }}
    >
      <ScrollView nestedScrollEnabled>
        <ScrollView horizontal nestedScrollEnabled>
          <View style={{ paddingVertical: space[2] }}>
            {shown.map((text, index) => {
              const at = index + 1;
              const mark = byLine.get(at);
              const parts = tokens[index] ?? [];
              const edge = mark ? (mark.severity === "error" ? colors.status.dangerFill : colors.status.warningFill) : at === chosenLine ? colors.status.infoFill : "transparent";
              return (
                <View
                  key={at}
                  style={{ alignItems: "flex-start", backgroundColor: mark ? mixColors(edge, colors.bg.raised, 4) : at === chosenLine ? colors.bg.highlight : "transparent", borderLeftColor: edge, borderLeftWidth: 3, flexDirection: "row", gap: space[2], paddingRight: space[3] }}
                >
                  <NativeText accessible={false} style={{ color: colors.text.faint, fontFamily: MONO, fontSize: scale.sm, lineHeight: line, minWidth: 28, paddingLeft: space[2], textAlign: "right", ...TABULAR }}>
                    {at}
                  </NativeText>
                  <View style={{ alignItems: "center", justifyContent: "center", width: 14 }}>
                    {mark ? (
                      <>
                        <InkContext.Provider value={mark.severity === "error" ? colors.status.danger : colors.status.warning}>
                          <Icon name={mark.severity === "error" ? "close" : "alert"} size={14} />
                        </InkContext.Provider>
                        <NativeText style={{ height: 0, opacity: 0 }}>{`${mark.severity === "error" ? "Error" : "Warning"} on line ${at}: ${mark.message}. `}</NativeText>
                      </>
                    ) : null}
                  </View>
                  <NativeText translate="no" style={{ color: colors.text.default, fontFamily: MONO, fontSize: scale.sm, lineHeight: line }}>
                    {parts.length === 0 ? " " : parts.map((token, k) => (token.kind === "plain" ? token.text : <NativeText key={k} style={{ color: kindColor[token.kind] }}>{token.text}</NativeText>))}
                  </NativeText>
                </View>
              );
            })}
          </View>
        </ScrollView>
      </ScrollView>
    </View>
  );
}
