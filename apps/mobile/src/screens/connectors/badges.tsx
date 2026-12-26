import type { AccountStatus, Environment } from "../../design/contract/connectors";
import { Badge } from "../../design/primitives";

// The two badges of an account (Spec 16 section 18.18): its mode, test money or real money, and its
// status. Both say it in words; the colour and the icon only back the word up.

export function modeWords(environment: Environment): string {
  return environment === "LIVE" ? "Live, real money" : "Sandbox, test money";
}

export function ModeBadge({ environment }: { environment: Environment }) {
  return environment === "LIVE" ? (
    <Badge label={ModeBadge.words({ environment })} tone="warning" icon="zap" />
  ) : (
    <Badge label={ModeBadge.words({ environment })} tone="info" icon="flask" />
  );
}
/** The word of the badge, for the name of a row that holds it. */
ModeBadge.words = ({ environment }: { environment: Environment }): string => (environment === "LIVE" ? "Live" : "Sandbox");

/** A venue's state, in words: Connected when an account of it is ready, live or halted. */
export function StateBadge({ connected }: { connected: boolean }) {
  return connected ? <Badge label="Connected" tone="success" icon="check" /> : <Badge label="Not connected" tone="muted" icon="plug" />;
}

export const STATUS_WORD: Record<AccountStatus, string> = {
  live: "Trading enabled",
  ready: "Ready",
  halted: "Halted",
  needs_auth: "Needs sign-in",
};

export function StatusBadge({ status, announce = false }: { status: AccountStatus; announce?: boolean }) {
  switch (status) {
    case "live":
      return <Badge label={STATUS_WORD.live} tone="success" dot announce={announce} />;
    case "halted":
      return <Badge label={STATUS_WORD.halted} tone="danger" icon="halt" announce={announce} />;
    case "needs_auth":
      return <Badge label={STATUS_WORD.needs_auth} tone="warning" icon="lock" announce={announce} />;
    case "ready":
      return <Badge label={STATUS_WORD.ready} tone="muted" icon="check" announce={announce} />;
  }
}
