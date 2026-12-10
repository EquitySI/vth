import type { ErrorView, IsoTime } from "../../design/contract/common";
import type { AccountStatus, AddAccountRequest, ConnectorForm, ConnectorInfo, VenueRow } from "../../design/contract/connectors";

// What the account center holds besides its data: the card that is open, the Add account dialog (its
// connector, its fields, the problems the command sent back, whether it is waiting). Pure, so the flow
// is tested without a screen.

export type Problem = { field: string; message: string };

export interface AddForm {
  /** The venue the account is on: the card the dialog was opened from, or the one chosen in the dialog. */
  venue: string;
  connector: string;
  account: string;
  /** One value per field of the connector, by name. */
  values: Record<string, string>;
  /** The connector's fields; null while they load. */
  form: ConnectorForm | null;
  /** Under the fields: local checks first, then what `connectors add` refused. */
  problems: Problem[];
  /** The command's own message when it refused, shown above the fields. */
  refusal: string | null;
  busy: boolean;
}

export interface ConnectorsUi {
  add: AddForm | null;
  /** The venue whose card is open, listing its accounts. */
  open: string | null;
}

export type ConnectorsAction =
  | { type: "toggle"; venue: string }
  | { type: "openAdd"; connector: string; venue: string }
  | { type: "closeAdd" }
  | { type: "select"; connector: string; venue: string }
  | { type: "formLoaded"; connector: string; form: ConnectorForm }
  | { type: "account"; value: string }
  | { type: "value"; name: string; value: string }
  | { type: "invalid"; problems: Problem[] }
  | { type: "sending" }
  | { type: "refused"; error: ErrorView }
  | { type: "added" };

export const initialConnectorsUi: ConnectorsUi = { add: null, open: null };

export function emptyForm(connector: string, venue: string, form: ConnectorForm | null = null): AddForm {
  return { venue, connector, account: "", values: {}, form, problems: [], refusal: null, busy: false };
}

/** Typing in a field takes away the problems of that field only. */
function without(add: AddForm, field: string): Problem[] {
  return add.problems.filter((problem) => problem.field !== field);
}

export function connectorsReducer(ui: ConnectorsUi, action: ConnectorsAction): ConnectorsUi {
  const { add } = ui;
  switch (action.type) {
    case "toggle":
      return { ...ui, open: ui.open === action.venue ? null : action.venue };
    case "openAdd":
      return { ...ui, add: emptyForm(action.connector, action.venue) };
    case "closeAdd":
      // A request in flight cannot be taken back: the dialog stays until it answers.
      return add?.busy ? ui : { ...ui, add: null };
    case "select":
      // A new connector has its own fields: the values of the old one go, the account name stays.
      return add && !add.busy
        ? { ...ui, add: { ...add, connector: action.connector, venue: action.venue, form: null, values: {}, problems: [], refusal: null } }
        : ui;
    case "formLoaded":
      // The answer of a connector the person has already left is dropped.
      return add && add.connector === action.connector ? { ...ui, add: { ...add, form: action.form } } : ui;
    case "account":
      return add && !add.busy ? { ...ui, add: { ...add, account: action.value, problems: without(add, "account"), refusal: null } } : ui;
    case "value":
      return add && !add.busy
        ? { ...ui, add: { ...add, values: { ...add.values, [action.name]: action.value }, problems: without(add, action.name), refusal: null } }
        : ui;
    case "invalid":
      return add ? { ...ui, add: { ...add, problems: action.problems, refusal: null } } : ui;
    case "sending":
      return add ? { ...ui, add: { ...add, problems: [], refusal: null, busy: true } } : ui;
    case "refused":
      return add ? { ...ui, add: { ...add, busy: false, problems: action.error.problems, refusal: action.error.message } } : ui;
    case "added":
      return { ...ui, add: null };
  }
}

const ACCOUNT_NAME = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;

/** The checks the form makes before it sends anything: the same rules `connectors add` applies. */
export function validateAdd(add: AddForm, connectors: readonly ConnectorInfo[]): Problem[] {
  const problems: Problem[] = [];
  const connector = connectors.find((item) => item.id === add.connector);
  if (!connector) {
    problems.push({ field: "connector", message: "Choose a connector. Its group says whether the account uses test money or real money." });
  } else if (!connector.installed) {
    problems.push({ field: "connector", message: `${connector.name} is not installed. Install the connector package at the PC's terminal first.` });
  }
  const name = add.account.trim();
  if (name === "") {
    problems.push({ field: "account", message: "Enter a name for the account, for example main or swing." });
  } else if (!ACCOUNT_NAME.test(name)) {
    problems.push({ field: "account", message: "Use letters, digits, - and _, up to 64, starting with a letter or a digit." });
  }
  for (const item of add.form?.fields ?? []) {
    const value = (add.values[item.name] ?? "").trim();
    if (value === "") {
      if (item.required) {
        problems.push({ field: item.name, message: `${item.label} is required.` });
      }
    } else if (item.pattern !== null && !new RegExp(item.pattern).test(value)) {
      problems.push({ field: item.name, message: item.help ? `${item.label} is not valid. ${item.help}` : `${item.label} is not valid.` });
    }
  }
  return problems;
}

export function requestOf(add: AddForm): AddAccountRequest {
  const fields: Record<string, string> = {};
  for (const item of add.form?.fields ?? []) {
    fields[item.name] = (add.values[item.name] ?? "").trim();
  }
  return { connector: add.connector, account: add.account.trim(), fields };
}

/** The connector the dialog starts on. From a card: the venue's sandbox connector, so a new account never starts on real
 * money; the live one when the venue has no test environment. From the header: the first sandbox connector. */
export function defaultConnector(connectors: readonly ConnectorInfo[], venue?: Pick<VenueRow, "sandbox" | "live"> | undefined): string {
  const usable = (id: string | null) => (id !== null && connectors.some((item) => item.id === id && item.installed) ? id : null);
  if (venue) {
    return usable(venue.sandbox) ?? usable(venue.live) ?? "";
  }
  return connectors.find((item) => item.kind === "sandbox" && item.installed)?.id ?? "";
}

/** The connector a chosen venue starts on: as `defaultConnector` for a venue of the table; for a bundled test connector, which
 * has no row there, its first installed connector. `null` is the header's button. */
export function connectorOf(connectors: readonly ConnectorInfo[], venues: readonly VenueRow[], venue: string | null): string {
  const row = venue === null ? undefined : venues.find((item) => item.venue === venue);
  if (venue !== null && row === undefined) {
    return connectors.find((item) => item.venue === venue && item.installed)?.id ?? "";
  }
  return defaultConnector(connectors, row);
}

/** An account whose status changed while the page was open: announced in words above the cards. */
export interface StatusChange {
  key: string;
  status: AccountStatus;
  at: IsoTime;
}
