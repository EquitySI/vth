import path from "node:path";
import ts from "typescript";
import { own } from "../own";

// Every text that the app builds from parts, read from its source with the types of the parts: a template, a sum of strings, a
// plural, and words and values side by side in an element, which `Host` looks up as one sentence. A part of a fixed text gives
// that text, a choice gives both sides, and a number gives 0, 1 and 2. What another part holds is not known here.

/** A part that is not known: a name, an amount, a date. */
const OPEN = "\u0000";
const COUNTS = ["0", "1", "2"];
/** What an open part can be; one of them has to fit. */
export const FILLS = [own("Xyz"), "1,234.50", "1,234.50 USDT", "2026-12-10", "2026-12-10 08:00", "8 Dec 07:00", "0.5.1"];
/** Functions that write a value as text: what they give is an open part, or the number itself. */
const WRITERS: Readonly<Record<string, readonly string[]>> = { formatCount: COUNTS, formatDecimalString: [OPEN], formatDate: [OPEN], formatDateTime: [OPEN], formatClock: [OPEN], formatDay: [OPEN], shortBarTime: [OPEN] };
/** The dash in the place of a value that is not there: it stands alone. */
const DASH = "EMPTY";
/** What draws nothing. */
const NOTHING = ts.TypeFlags.Null | ts.TypeFlags.Undefined | ts.TypeFlags.BooleanLike;
/** More forms than this are not read: the reader says so and does not drop them. */
const MOST = 400;

export interface BuiltText {
  /** `src/screens/feed/words.ts:12`. */
  at: string;
  /** A text with 0, 1 and 2 in it, and its open parts filled in each way. */
  ways: string[];
}

/** Names of props and fields that nobody reads. */
const UNREAD = new Set(["key", "id", "testID", "nativeID", "d", "transform", "address", "href", "pathname"]);
/** What the app sends, keeps or draws, and the catalog itself. */
const APART = /^src\/(api|connection|logic|design\/i18n)\/|\/__tests__\/|\.d\.ts$/;

function uniq(texts: readonly string[]): string[] {
  const forms = [...new Set(texts)];
  if (forms.length > MOST) {
    throw new Error(`A text has ${forms.length} forms, such as "${forms[0] ?? ""}".`);
  }
  return forms;
}

const joined = (parts: readonly (readonly string[])[]): string[] => parts.reduce<string[]>((before, part) => uniq(before.flatMap((left) => part.map((right) => left + right))), [""]);

/** Each open part in each way. Many open parts are all filled alike. */
function filled(text: string): string[] {
  const parts = text.split(OPEN);
  return parts.length > 4 ? FILLS.map((fill) => parts.join(fill)) : joined(parts.flatMap((part, at) => (at === 0 ? [[part]] : [FILLS, [part]])));
}

class Reader {
  constructor(private readonly checker: ts.TypeChecker) {}

  /** The texts an expression can give. `known` are the arguments of the function it stands in. */
  texts(node: ts.Expression, known: ReadonlyMap<ts.Symbol, string[]> = new Map(), depth = 0): string[] {
    const go = (inner: ts.Expression) => this.texts(inner, known, depth);
    if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isNonNullExpression(node)) {
      return go(node.expression);
    }
    if (ts.isStringLiteralLike(node) || ts.isNumericLiteral(node)) {
      return [node.text];
    }
    if (ts.isTemplateExpression(node)) {
      return joined([[node.head.text], ...node.templateSpans.flatMap((span) => [go(span.expression), [span.literal.text]])]);
    }
    if (ts.isConditionalExpression(node)) {
      const asked = this.checker.getSymbolAtLocation(node.condition);
      if (asked && known.get(asked)?.length === 0) {
        return go(node.whenFalse);
      }
      return uniq([...go(node.whenTrue), ...go(node.whenFalse)]);
    }
    if (ts.isBinaryExpression(node)) {
      const sign = node.operatorToken.kind;
      if (sign === ts.SyntaxKind.PlusToken && this.isText(node)) {
        return joined([go(node.left), go(node.right)]);
      }
      if (sign === ts.SyntaxKind.QuestionQuestionToken || sign === ts.SyntaxKind.BarBarToken) {
        // A text falls back to nothing only for the types: "" is no form of it.
        return uniq([...go(node.left), ...go(node.right).filter((text) => text !== "")]);
      }
    }
    if (ts.isIdentifier(node)) {
      if (node.text === DASH) {
        return [];
      }
      const symbol = this.checker.getSymbolAtLocation(node);
      const given = symbol && known.get(symbol);
      if (given) {
        return given;
      }
      const from = symbol?.valueDeclaration;
      if (depth < 6 && from && ts.isVariableDeclaration(from) && from.initializer && ts.isIdentifier(from.name) && this.isText(node)) {
        return this.texts(from.initializer, known, depth + 1);
      }
    }
    if (ts.isCallExpression(node)) {
      const answer = this.answer(node, known, depth);
      if (answer) {
        return answer;
      }
    }
    return this.ofType(node);
  }

  isText(node: ts.Expression): boolean {
    return (this.checker.getTypeAtLocation(node).flags & ts.TypeFlags.StringLike) !== 0;
  }

  /** The texts of a value among the words of an element, with "" when it can be nothing; null: it is an element. */
  words(node: ts.Expression): string[] | null {
    const type = this.checker.getTypeAtLocation(node);
    const kinds = type.isUnion() ? type.types : [type];
    if (!kinds.every((one) => (one.flags & (ts.TypeFlags.StringLike | ts.TypeFlags.NumberLike | NOTHING)) !== 0)) {
      return null;
    }
    return uniq([...this.texts(node), ...(kinds.some((one) => (one.flags & NOTHING) !== 0) ? [""] : [])]);
  }

  /** What a call gives: a plural in its three forms, or the texts of a function of the app. */
  private answer(node: ts.CallExpression, known: ReadonlyMap<ts.Symbol, string[]>, depth: number): string[] | null {
    const given = node.arguments.map((argument) => (ts.isSpreadElement(argument) ? [OPEN] : this.texts(argument, known, depth + 1)));
    const writer = WRITERS[node.expression.getText()];
    if (writer) {
      return [...writer];
    }
    if (node.expression.getText() === "plural") {
      const [, one = [], many = one.map((word) => `${word}s`)] = given;
      return [...many.map((word) => `0 ${word}`), ...one.map((word) => `1 ${word}`), ...many.map((word) => `2 ${word}`)];
    }
    const signature = this.checker.getResolvedSignature(node);
    const called = signature?.declaration;
    if (depth > 4 || !signature || !called || !("body" in called) || !called.body || called.getSourceFile().fileName.includes("/node_modules/")) {
      return null;
    }
    const type = this.checker.getReturnTypeOfSignature(signature);
    if (!(type.isUnion() ? type.types : [type]).some((one) => (one.flags & ts.TypeFlags.StringLike) !== 0)) {
      return null;
    }
    const inside = new Map(known);
    called.parameters.forEach((parameter, at) => {
      const symbol = this.checker.getSymbolAtLocation(parameter.name);
      // An argument that is left out gives nothing.
      if (symbol && (at < given.length || parameter.questionToken)) {
        inside.set(symbol, given[at] ?? []);
      }
    });
    const texts = uniq(returned(called.body as ts.ConciseBody).flatMap((one) => this.texts(one, inside, depth + 1)));
    return texts.length > 0 ? texts : null;
  }

  private ofType(node: ts.Expression): string[] {
    const type = this.checker.getTypeAtLocation(node);
    return uniq(
      (type.isUnion() ? type.types : [type]).flatMap((one) => {
        if (one.isStringLiteral()) {
          return [one.value];
        }
        if ((one.flags & ts.TypeFlags.NumberLike) !== 0) {
          return COUNTS;
        }
        return (one.flags & NOTHING) !== 0 ? [] : [OPEN];
      }),
    );
  }
}

function returned(body: ts.ConciseBody): ts.Expression[] {
  if (!ts.isBlock(body)) {
    return [body];
  }
  const found: ts.Expression[] = [];
  const visit = (node: ts.Node): void => {
    if (ts.isReturnStatement(node) && node.expression) {
      found.push(node.expression);
    } else if (!ts.isFunctionLike(node)) {
      ts.forEachChild(node, visit);
    }
  };
  visit(body);
  return found;
}

interface Run {
  first: ts.Node;
  parts: ts.Node[];
  texts: string[];
}

/** Words in an element as they are drawn: lines are one, with a space between them and none at a line's end. */
const written = (text: string): string => text.replace(/^\s*\n\s*|\s*\n\s*$/g, "").replace(/\s*\n\s*/g, " ");

/** The words and values that stand side by side in an element, each run as one text. */
function runs(node: ts.JsxElement | ts.JsxFragment, reader: Reader): Run[] {
  const found: Run[] = [];
  let run: { node: ts.Node; texts: string[] }[] = [];
  const end = () => {
    const [first] = run;
    if (first && run.length > 1) {
      found.push({ first: first.node, parts: run.map((part) => part.node), texts: joined(run.map((part) => part.texts)) });
    }
    run = [];
  };
  for (const child of node.children) {
    if (ts.isJsxText(child)) {
      if (!child.containsOnlyTriviaWhiteSpaces) {
        run.push({ node: child, texts: [written(child.text)] });
      }
      continue;
    }
    const texts = ts.isJsxExpression(child) && child.expression ? reader.words(child.expression) : null;
    if (texts) {
      run.push({ node: child, texts });
    } else {
      end();
    }
  }
  end();
  return found;
}

/** Every text of the app that is built from parts. */
export function builtTexts(root: string): BuiltText[] {
  const { config } = ts.readConfigFile(path.join(root, "tsconfig.json"), ts.sys.readFile) as { config: unknown };
  const { options, fileNames } = ts.parseJsonConfigFileContent(config, ts.sys, root);
  const nameOf = (file: string) => path.relative(root, file).split(path.sep).join("/");
  const ours = fileNames.filter((file) => /^(src|app)\//.test(nameOf(file)) && !APART.test(nameOf(file)));
  const program = ts.createProgram(ours, { ...options, noEmit: true });
  const reader = new Reader(program.getTypeChecker());
  const found: BuiltText[] = [];
  /** What was read as a part of a longer text. */
  const read = new Set<ts.Node>();
  for (const file of ours) {
    const source = program.getSourceFile(file);
    const add = (node: ts.Node, texts: readonly string[]) => {
      const at = `${nameOf(file)}:${ts.getLineAndCharacterOfPosition(node.getSourceFile(), node.getStart()).line + 1}`;
      // Without a space it is an address or a name in the code.
      texts.filter((text) => /\p{L}/u.test(text) && /\s/.test(text.trim())).forEach((text) => found.push({ at, ways: filled(text) }));
    };
    const visit = (node: ts.Node): void => {
      if (ts.isThrowStatement(node) || ((ts.isJsxAttribute(node) || ts.isPropertyAssignment(node)) && UNREAD.has(node.name.getText()))) {
        return;
      }
      if (ts.isJsxElement(node) || ts.isJsxFragment(node)) {
        runs(node, reader).forEach(({ first, texts, parts }) => {
          add(first, texts);
          parts.forEach((part) => read.add(part));
        });
      }
      if (read.has(node)) {
        return;
      }
      const sum = ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken && reader.isText(node);
      if (sum || ts.isTemplateExpression(node) || (ts.isCallExpression(node) && node.expression.getText() === "plural")) {
        add(node, reader.texts(node));
        return;
      }
      ts.forEachChild(node, visit);
    };
    if (source) {
      visit(source);
    }
  }
  return found;
}
