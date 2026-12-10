import { createContext, useContext } from "react";
import type { AccountHead } from "../../design/contract/connectors";
import type { LiveAccount } from "../../design/contract/overview";

// The accounts the palette can halt, and what happens once one is halted. The shell provides them around the palette,
// so the palette itself imports no store, router or API: it reads this and shows a Halt item for each account that is
// not halted.

export interface HaltAccounts {
  /** The shell's accounts (Spec 16 section 18.1). */
  accounts: readonly LiveAccount[];
  /** The halt was answered: the shell says so and the views that show the account learn it. */
  onHalted: (head: AccountHead) => void;
}

export const HaltAccountsContext = createContext<HaltAccounts | null>(null);

export function useHaltAccounts(): HaltAccounts | null {
  return useContext(HaltAccountsContext);
}
