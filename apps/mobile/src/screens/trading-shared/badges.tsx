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

export const STATUS_WORD: Record<AccountStatus, string> = {
  live: "Trading enabled",
  ready: "Ready",
  halted: "Halted",
  needs_auth: "Needs sign-in",
};
