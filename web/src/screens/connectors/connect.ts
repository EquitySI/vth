import { commandCall, fieldsBody, type AccountView, type AuthResult } from "../../api/connectors";
import { ApiError, type ErrorView } from "../../design/contract/common";
import { challengeOf, codeInputs, isExpired, type Challenge, type CodeEntry } from "./otp";

// Connect, as the account page and the Add connection dialog run it: `connectors auth KEY` with no input logs in with the
// stored credentials (the service falls back on them, `connectors/auth.py`); a venue that asks for a code answers with its
// challenge step, and the code goes back on stdin, never in the arguments. Nothing here keeps a code or a secret.

export type ConnectOutcome = { kind: "connected"; account: AccountView } | { kind: "challenge"; challenge: Challenge };

const auth = (key: string, inputs?: Record<string, string>, resend = false): Promise<AuthResult> => {
  const body = fieldsBody(inputs);
  return commandCall<AuthResult>(["connectors", "auth", key, ...(resend ? ["--resend"] : []), ...(body ? ["--fields-file", "-"] : [])], body);
};

/** What one `connectors auth` answered: signed in, or the code the venue asks for. Any other step (the credentials are
 * missing) is a refusal the page says in words: the person signs in with the venue's own steps. */
function outcomeOf(key: string, result: AuthResult): ConnectOutcome {
  if (result.authenticated || !result.step || result.step.kind === "complete") {
    return { kind: "connected", account: result.account };
  }
  if (result.step.kind === "challenge") {
    return { kind: "challenge", challenge: challengeOf(result.step) };
  }
  throw new ApiError({
    code: "CONNECTOR_AUTH_REQUIRED",
    message: `${key} has no stored credentials for '${result.step.title}'. Sign in with the venue's own steps.`,
    problems: [],
    retryable: false,
    command: "connectors auth",
  });
}

export interface ConnectApi {
  /** Log in with the stored credentials. */
  connect: (key: string) => Promise<ConnectOutcome>;
  /** Send the code: signed in, or (rarely) another code. Rejects with the venue's refusal (`CONNECTOR_AUTH_FAILED`) or
   * `CONNECTOR_CHALLENGE_EXPIRED`. */
  verify: (key: string, entry: CodeEntry) => Promise<ConnectOutcome>;
  /** A new code: `connectors auth KEY --resend` with the way where the venue sends one on request, else the login starts
   * again once the old code ended (the service drops an ended step on the first call). */
  resend: (key: string, entry: CodeEntry) => Promise<Challenge>;
}

async function restart(key: string): Promise<ConnectOutcome> {
  try {
    return outcomeOf(key, await auth(key));
  } catch (error) {
    const view = (error as { view?: ErrorView }).view;
    if (view && isExpired(view)) {
      return outcomeOf(key, await auth(key));
    }
    throw error;
  }
}

export const connectApi: ConnectApi = {
  connect: async (key) => outcomeOf(key, await auth(key)),
  verify: async (key, entry) => outcomeOf(key, await auth(key, codeInputs(entry.challenge, entry.code, entry.way))),
  async resend(key, entry) {
    const { challenge } = entry;
    const outcome = challenge.sendable
      ? outcomeOf(key, await auth(key, challenge.wayField ? { [challenge.wayField]: entry.way } : undefined, true))
      : await restart(key);
    if (outcome.kind === "challenge") {
      return outcome.challenge;
    }
    throw new ApiError({ code: "CONNECTED", message: `${key} is signed in: no code is needed.`, problems: [], retryable: false, command: "connectors auth" });
  },
};
