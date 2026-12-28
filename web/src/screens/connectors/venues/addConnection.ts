import type { AccountView, FieldSpec } from "../../../api/connectors";
import type { ErrorView } from "../../../design/contract/common";
import { codeReducer, startCode, type Challenge, type CodeAction, type CodeEntry } from "../otp";
import { connectorFor, type ConnectionRequest, type ConnectorVenue, type TestResult } from "./api";

// The Add connection flow: the venue, the form its connector declares, a test, a save, and for a venue that asks for one
// the code (Confirm) before Done. Pure, so the flow is tested without a screen. The address holds the venue (`?add=<venue>`);
// the values typed live only here, in memory, while the dialog is open.

export type Problem = { field: string; message: string };
export type AddStep = "credentials" | "challenge" | "complete";

export interface AddConnection {
  venue: string;
  /** The account name; the connection is `<connector>:<name>`. */
  name: string;
  /** The id of the connector chosen: it decides between test money and real money. */
  connector: string;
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
  /** The code the venue asked for; null before the venue asks. */
  code: CodeEntry | null;
  /** The connection that was saved and waits for its code. */
  key: string | null;
  /** The connection that was made. */
  account: AccountView | null;
}

export type AddAction =
  | { type: "venue"; venue: string; name: string; connector: string }
  | { type: "name"; value: string }
  /** Another connector of the venue, with the name a new account of it gets. */
  | { type: "connector"; value: string; name: string }
  | { type: "value"; field: string; value: string }
  | { type: "testing" }
  | { type: "tested"; result: TestResult }
  | { type: "testFailed"; error: ErrorView }
  /** The dialog closed: the values typed go, even while a test is on its way. */
  | { type: "close" }
  | { type: "saving" }
  | { type: "asked"; challenge: Challenge; key: string }
  | { type: "saved"; account: AccountView }
  | { type: "invalid"; problems: Problem[] }
  | { type: "refused"; error: ErrorView }
  | { type: "verified"; account: AccountView }
  | { type: "code"; action: CodeAction };

export function startAdd(venue: string, name: string, connector = ""): AddConnection {
  return { venue, name, connector, values: {}, step: "credentials", problems: [], refusal: null, refusedOn: "save", busy: null, test: null, code: null, key: null, account: null };
}

/** Typing in a field takes away the problems of that field and the test result: the keys changed. */
const without = (add: AddConnection, field: string): Problem[] => add.problems.filter((problem) => problem.field !== field);

export function addReducer(add: AddConnection, action: AddAction): AddConnection {
  switch (action.type) {
    case "venue":
      // Another venue has other fields: the values of the old one go.
      return add.busy ? add : startAdd(action.venue, action.name, action.connector);
    case "name":
      return add.busy ? add : { ...add, name: action.value, problems: without(add, "name"), refusal: null };
    case "connector":
      // Another connector has its own fields: what was typed stays only where the names agree (the request sends its own).
      return add.busy ? add : { ...add, connector: action.value, name: action.name, test: null, problems: [], refusal: null };
    case "value":
      return add.busy ? add : { ...add, values: { ...add.values, [action.field]: action.value }, problems: without(add, action.field), refusal: null, test: null };
    case "testing":
      return { ...add, busy: "test", test: null, problems: [], refusal: null };
    case "tested":
      return { ...add, busy: null, test: action.result };
    case "testFailed":
      return { ...add, busy: null, problems: action.error.problems, refusal: action.error.message, refusedOn: "test" };
    case "close":
      return startAdd("", "");
    case "saving":
      return { ...add, busy: "save", test: null, problems: [], refusal: null };
    case "asked":
      return { ...add, busy: null, step: "challenge", code: startCode(action.challenge), key: action.key };
    case "saved":
      return { ...add, busy: null, step: "complete", account: action.account, values: {} };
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

/** The step for a connector that is not installed, when the server gives none of its own. */
export const INSTALL_STEP = "Install the connector package at the PC's terminal";

/** The connector a new connection starts on: test money first, so it never starts on real money when it need not. */
export const defaultConnector = (venue: ConnectorVenue | undefined): string => venue?.connectors[0]?.connector ?? "";

/** The fields the form draws: those of the connector chosen; none for a venue that cannot be added. */
export function fieldsOf(venue: ConnectorVenue | undefined, connector: string): FieldSpec[] {
  return connectorFor(venue, connector)?.fields ?? [];
}

/** A connection can be added to the venue now: one of its connectors is installed. */
export const canAdd = (venue: ConnectorVenue): boolean => venue.connectors.length > 0;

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
  const chosen = connectorFor(venue, add.connector);
  if (!chosen) {
    return [{ field: "venue", message: `${venue.name} is not installed. Install its package first.` }];
  }
  const problems: Problem[] = [];
  const name = add.name.trim();
  if (!NAME.test(name)) {
    problems.push({ field: "name", message: name === "" ? "Enter a name for the connection." : "Use letters, digits, . - and _, up to 64, starting with a letter or a digit." });
  } else if (taken.includes(`${chosen.connector}:${name}`)) {
    problems.push({ field: "name", message: `${chosen.connector}:${name} is already a connection; choose another name.` });
  }
  for (const item of chosen.fields) {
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
  const chosen = connectorFor(venue, add.connector);
  if (!chosen) {
    return null;
  }
  const values: Record<string, string> = {};
  for (const item of chosen.fields) {
    const value = (add.values[item.name] ?? "").trim();
    if (value !== "") {
      values[item.name] = value;
    }
  }
  return { venue: venue.id, connector: chosen.connector, name: add.name.trim(), values };
}
