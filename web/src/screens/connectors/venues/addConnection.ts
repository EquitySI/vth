import type { AccountView, FieldSpec } from "../../../api/connectors";
import type { ErrorView } from "../../../design/contract/common";
import { codeReducer, startCode, type Challenge, type CodeAction, type CodeEntry } from "../otp";
import { modeFor, type ConnectionMode, type ConnectionRequest, type ConnectorVenue, type TestResult } from "./api";

// The Add connection flow: the venue, the form its connector declares, a test, a save, and for a venue that asks for one
// the code (Confirm) before Done. Pure, so the flow is tested without a screen. The address holds the venue (`?add=<venue>`);
// the values typed live only here, in memory, while the dialog is open.

export type Problem = { field: string; message: string };
export type AddStep = "credentials" | "challenge" | "complete";

export interface AddConnection {
  venue: string;
  /** The account name; the connection is `<connector>:<name>`. */
  name: string;
  mode: ConnectionMode;
  /** By field name. */
  values: Record<string, string>;
  step: AddStep;
  /** Under the fields: what the form checked, then what `connectors add` refused. */
  problems: Problem[];
  /** The command's own words when it refused, above the fields, and which button it answered. */
  refusal: string | null;
  refusedOn: "test" | "save";
  busy: "test" | "save" | null;
  /** What the venue said to the last test. */
  test: TestResult | null;
  /** Drafts of a test that could not be removed: named so the person can delete them. */
  left: string[];
  /** The code the venue asked for; null before the venue asks. */
  code: CodeEntry | null;
  /** The connection that was saved and waits for its code. */
  key: string | null;
  /** The connection that was made. */
  account: AccountView | null;
  /** Saved, but the venue refused the sign-in: its words. */
  signIn: string | null;
}

export type AddAction =
  | { type: "venue"; venue: string; name: string; mode: ConnectionMode }
  | { type: "name"; value: string }
  | { type: "mode"; value: ConnectionMode }
  | { type: "value"; field: string; value: string }
  | { type: "testing" }
  | { type: "tested"; result: TestResult }
  | { type: "testFailed"; error: ErrorView }
  | { type: "removed"; draft: string }
  /** The dialog closed: the values typed go, even while a test is on its way; the drafts left stay named. */
  | { type: "close" }
  /** A test that ended after its dialog closed: only a draft it could not remove is kept, to be named. */
  | { type: "lateTest"; result: TestResult }
  | { type: "saving" }
  | { type: "asked"; challenge: Challenge; key: string }
  | { type: "saved"; account: AccountView; refused: string | null }
  | { type: "invalid"; problems: Problem[] }
  | { type: "refused"; error: ErrorView }
  | { type: "verified"; account: AccountView }
  | { type: "code"; action: CodeAction };

export function startAdd(venue: string, name: string, mode: ConnectionMode = "test"): AddConnection {
  return { venue, name, mode, values: {}, step: "credentials", problems: [], refusal: null, refusedOn: "save", busy: null, test: null, left: [], code: null, key: null, account: null, signIn: null };
}

/** Typing in a field takes away the problems of that field and the test result: the keys changed. */
const without = (add: AddConnection, field: string): Problem[] => add.problems.filter((problem) => problem.field !== field);

export function addReducer(add: AddConnection, action: AddAction): AddConnection {
  switch (action.type) {
    case "venue":
      // Another venue has other fields: the values of the old one go. Drafts left behind stay named.
      return add.busy ? add : { ...startAdd(action.venue, action.name, action.mode), left: add.left };
    case "name":
      return add.busy ? add : { ...add, name: action.value, problems: without(add, "name"), refusal: null };
    case "mode":
      return add.busy ? add : { ...add, mode: action.value, test: null, problems: [], refusal: null };
    case "value":
      return add.busy ? add : { ...add, values: { ...add.values, [action.field]: action.value }, problems: without(add, action.field), refusal: null, test: null };
    case "testing":
      return { ...add, busy: "test", test: null, problems: [], refusal: null };
    case "tested":
      return { ...add, busy: null, test: action.result, left: action.result.left ? [...add.left, action.result.draft] : add.left };
    case "testFailed":
      return { ...add, busy: null, problems: action.error.problems, refusal: action.error.message, refusedOn: "test" };
    case "close":
      return { ...startAdd("", ""), left: add.left };
    case "lateTest":
      return action.result.left ? { ...add, left: [...add.left, action.result.draft] } : add;
    case "removed":
      return { ...add, left: add.left.filter((draft) => draft !== action.draft) };
    case "saving":
      return { ...add, busy: "save", test: null, problems: [], refusal: null };
    case "asked":
      return { ...add, busy: null, step: "challenge", code: startCode(action.challenge), key: action.key };
    case "saved":
      return { ...add, busy: null, step: "complete", account: action.account, signIn: action.refused, values: {} };
    case "invalid":
      return { ...add, problems: action.problems, refusal: null, test: null };
    case "refused":
      return { ...add, busy: null, problems: action.error.problems, refusal: action.error.message, refusedOn: "save", test: null };
    case "verified":
      return { ...add, step: "complete", account: action.account, code: null, values: {} };
    case "code":
      return add.code ? { ...add, code: codeReducer(add.code, action.action) } : add;
  }
}

/** The default name of a new connection on a connector: `main`, then `main-2`, the first no account of it uses. */
export function defaultName(connector: string, taken: readonly string[]): string {
  let n = 1;
  const name = () => (n === 1 ? "main" : `main-${n}`);
  while (taken.includes(`${connector}:${name()}`)) {
    n += 1;
  }
  return name();
}

const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/** The fields the form draws: those of the connector of the mode chosen; none for a venue that cannot be added. */
export function fieldsOf(venue: ConnectorVenue | undefined, mode: ConnectionMode): FieldSpec[] {
  return modeFor(venue, mode)?.fields ?? [];
}

/** The modes a venue can be added in now: test first, the way a new connection should start. */
export function modesOf(venue: ConnectorVenue | undefined): ConnectionMode[] {
  return (["test", "live"] as const).filter((mode) => modeFor(venue, mode) !== null);
}

/** A connection can be added to the venue now: its live package is installed, or it has a test environment. */
export const canAdd = (venue: ConnectorVenue): boolean => modesOf(venue).length > 0;

/** What one field says about its value as it is typed: a pattern that does not match. Empty says nothing. */
export function patternProblem(item: FieldSpec, value: string): string | undefined {
  if (value === "" || !item.pattern) {
    return undefined;
  }
  let pattern: RegExp;
  try {
    pattern = new RegExp(item.pattern);
  } catch {
    return undefined;
  }
  if (pattern.test(value)) {
    return undefined;
  }
  return item.help ? `${item.label} is not valid. ${item.help}` : `${item.label} is not valid.`;
}

/** The checks the form makes before it sends anything. */
export function validateAdd(add: AddConnection, venue: ConnectorVenue | undefined, taken: readonly string[]): Problem[] {
  if (!venue) {
    return [{ field: "venue", message: "Choose a venue." }];
  }
  const mode = modeFor(venue, add.mode);
  if (!mode) {
    return [{ field: "venue", message: `${venue.name} is not installed. Install its package first.` }];
  }
  const problems: Problem[] = [];
  const name = add.name.trim();
  if (!NAME.test(name)) {
    problems.push({ field: "name", message: name === "" ? "Enter a name for the connection." : "Use letters, digits, . - and _, up to 64, starting with a letter or a digit." });
  } else if (taken.includes(`${mode.connector}:${name}`)) {
    problems.push({ field: "name", message: `${mode.connector}:${name} is already a connection; choose another name.` });
  }
  for (const item of mode.fields) {
    const value = (add.values[item.name] ?? "").trim();
    if (value === "") {
      if (item.required) {
        problems.push({ field: item.name, message: `${item.label} is required.` });
      }
    } else {
      const bad = patternProblem(item, value);
      if (bad) {
        problems.push({ field: item.name, message: bad });
      }
    }
  }
  return problems;
}

export function requestOf(add: AddConnection, venue: ConnectorVenue): ConnectionRequest | null {
  const mode = modeFor(venue, add.mode);
  if (!mode) {
    return null;
  }
  const values: Record<string, string> = {};
  for (const item of mode.fields) {
    const value = (add.values[item.name] ?? "").trim();
    if (value !== "") {
      values[item.name] = value;
    }
  }
  return { venue: venue.id, connector: mode.connector, name: add.name.trim(), values };
}
