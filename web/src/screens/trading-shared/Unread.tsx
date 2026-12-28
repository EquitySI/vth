import type { TradingAccount } from "../../design/contract/trading";
import { EmptyState, Notice, Text } from "../../design/primitives";

// What the Orders and Positions views say about the accounts whose rows are not on the list: still being read, failed (with
// their own Retry), needing a sign-in, or without their connector. An account that has not answered may hold anything, so
// the views never say "none" for it.

export type Part = "orders" | "positions";

/** The accounts whose first answer has not come yet: what they have is not known. */
export const waitingFor = (accounts: readonly TradingAccount[], part: Part): TradingAccount[] =>
  accounts.filter((account) => account.read === "reading" && (part === "orders" ? account.open_orders : account.positions) === null);

const keys = (accounts: readonly TradingAccount[]): string => accounts.map((account) => account.key).join(", ");

export function Unread({ accounts, part, onRetryAccount }: { accounts: readonly TradingAccount[]; part: Part; onRetryAccount: (key: string) => void }) {
  const failed = accounts.filter((account) => account.read === "failed");
  const reading = waitingFor(accounts, part);
  const gone = accounts.filter((account) => account.status === "unavailable");
  const signIn = accounts.filter((account) => account.read === "not_read" && account.status !== "unavailable");
  return (
    <>
      {failed.map((account) => (
        <Notice key={account.key} tone="warning" title={`${account.key} could not be read`} action={{ label: "Retry", onPress: () => onRetryAccount(account.key) }}>
          {account.error?.message ?? "The read failed."}
        </Notice>
      ))}
      {reading.length > 0 ? <Text size="sm" tone="muted">{`Reading ${keys(reading)}...`}</Text> : null}
      {signIn.length > 0 ? <Text size="sm" tone="muted">{`Not read, needs sign-in: ${keys(signIn)}`}</Text> : null}
      {gone.length > 0 ? <Text size="sm" tone="muted">{`Not read, its connector is not installed: ${keys(gone)}`}</Text> : null}
    </>
  );
}

/** The empty list when no account at all was read: what the accounts have is not known. */
export function NothingRead({ part, onAccounts }: { part: Part; onAccounts: () => void }) {
  return (
    <EmptyState icon="plug" title="No account was read" action={{ label: "Open Accounts", onPress: onAccounts, variant: "secondary" }}>
      <Text tone="muted">{part === "orders" ? "Its orders show here once an account is signed in and answers." : "Its positions show here once an account is signed in and answers."}</Text>
    </EmptyState>
  );
}

/** Whether every account answered, or at least one did: decides between "none" and "none in those that were read". */
export function coverage(accounts: readonly TradingAccount[]): "all" | "some" | "none" {
  const answered = accounts.filter((account) => account.read === "read" || (account.read === "reading" && (account.open_orders !== null || account.positions !== null))).length;
  return answered === 0 ? "none" : answered === accounts.length ? "all" : "some";
}
