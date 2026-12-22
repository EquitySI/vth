import type { ExampleFund, ExampleItem, ExampleStatus } from "../../design/contract/settings";
import type { IconName } from "../../design/primitives";
import { countsOf, firstFailed } from "./fund";

// The first-run welcome: what the page shows for a status of the example fund, and the words it says. The page offers
// the full example once, follows the job on the page after the press, and ends with what was made.

export type WelcomeShape =
  /** Three facts, Set up full example, Start empty. */
  | "offer"
  /** A setup runs: this page's, or one it found. */
  | "running"
  /** An undo runs, or examples are being generated: the offer waits. */
  | "busy"
  /** The setup this page started ended: what was made, and what needs the person. */
  | "done"
  /** A step failed or the setup was stopped: Set up again adds only what is missing. */
  | "partial"
  /** The example was set up before this visit. */
  | "already";

export function welcomeShape(status: ExampleStatus, startedHere: boolean): WelcomeShape {
  if (status.busy) {
    return "busy";
  }
  switch (status.phase) {
    case "running":
      return "running";
    case "undoing":
      return "busy";
    case "partial":
      return "partial";
    case "set_up":
      return startedHere ? "done" : "already";
    case "not_set_up":
    case "undone":
      return "offer";
  }
}

export interface WelcomeFact {
  icon: IconName;
  title: string;
  line: string;
}

/** The three facts of the offer, counted from the manifest. */
export function welcomeFacts(fund: ExampleFund): WelcomeFact[] {
  const n = countsOf(fund);
  return [
    { icon: "bot", title: "A team to look at", line: `${n.agents} agents in ${n.departments} departments, hired from templates and not started.` },
    { icon: "flask", title: "Research to open", line: `${n.alphas} demo alphas, a simulated dataset, backtests, optimizations and a strategy.` },
    { icon: "shield", title: "Safe by design", line: "No live account, no paper session and no order. Secrets are skipped and stay masked." },
  ];
}

/** Over the accounts that wait for the person: "2 accounts need you: a secret or a one-time code." */
export const needsTitle = (accounts: readonly ExampleItem[]): string => `${accounts.length} ${accounts.length === 1 ? "account needs" : "accounts need"} a secret or a one-time code. The rest of the example works without.`;

/** Why the setup is not whole, in one line. */
export function partialTitle(status: ExampleStatus): string {
  const failed = firstFailed(status);
  return failed ? `Step ${failed.index} failed: ${failed.label}` : "The setup was stopped before its end";
}
