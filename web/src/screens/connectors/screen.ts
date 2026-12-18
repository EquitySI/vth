import type { IsoTime } from "../../design/contract/common";
import type { AccountStatus } from "../../design/contract/connectors";

// What the account center holds besides its data: the venue that narrows the accounts. Pure, so it is tested without a
// screen. Adding an account is the venue's form on the Connectors page (`screens/connectors/venues`).

export interface ConnectorsUi {
  /** The venue whose accounts are the only ones shown; null shows every account. */
  open: string | null;
}

export type ConnectorsAction = { type: "toggle"; venue: string };

export const initialConnectorsUi: ConnectorsUi = { open: null };

export function connectorsReducer(ui: ConnectorsUi, action: ConnectorsAction): ConnectorsUi {
  switch (action.type) {
    case "toggle":
      return { ...ui, open: ui.open === action.venue ? null : action.venue };
  }
}

/** An account whose status changed while the page was open: announced in words above the tables. */
export interface StatusChange {
  key: string;
  status: AccountStatus;
  at: IsoTime;
}
