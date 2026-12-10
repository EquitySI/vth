import type { ErrorView } from "../../design/contract/common";
import type { AssignPreview, AssignTarget, Gate, VersionRef } from "../../design/contract/strategies";
import { barTimeText, gateName, parseVersion, versionName } from "../strategy-shared/words";

// What the switch dialog holds besides its preview (Spec 16 section 18.39, `SwitchView`): what was typed, the
// confirm on its way, and how it ended. And the rules and sentences of the dialog, as pure functions.

/** Orders a page: a switch can move many instruments. */
export const ORDERS_PAGE = 50;

export interface SwitchUi {
  /** What the person typed: a live account is typed in full. */
  typed: string;
  confirming: boolean;
  /** The preview as confirmed. */
  done: AssignPreview | null;
  failure: ErrorView | null;
  orders: number;
}

export type SwitchAction =
  | { type: "typed"; value: string }
  | { type: "confirm" }
  | { type: "confirmed"; preview: AssignPreview }
  | { type: "failed"; error: ErrorView }
  | { type: "again" }
  | { type: "moreOrders" };

export const initialSwitchUi = (): SwitchUi => ({ typed: "", confirming: false, done: null, failure: null, orders: ORDERS_PAGE });

export function switchReducer(ui: SwitchUi, action: SwitchAction): SwitchUi {
  switch (action.type) {
    case "typed":
      return ui.confirming ? ui : { ...ui, typed: action.value };
    case "confirm":
      return ui.confirming || ui.done || ui.failure ? ui : { ...ui, confirming: true };
    case "confirmed":
      return ui.confirming ? { ...ui, confirming: false, done: action.preview } : ui;
    case "failed":
      return ui.confirming ? { ...ui, confirming: false, failure: action.error } : ui;
    case "again":
      // A new preview is a new question: the account is typed again.
      return initialSwitchUi();
    case "moreOrders":
      return { ...ui, orders: ui.orders + ORDERS_PAGE };
  }
}

export const failedGates = (preview: AssignPreview): Gate[] => preview.gates.filter((gate) => !gate.ok);

/** A live account is typed in full before it is switched. */
export const needsTyping = (preview: AssignPreview) => preview.environment === "LIVE";

/** The `action` a preview of this target answers with (Spec 40 section 11.5). */
export const actionOf = (target: AssignTarget): AssignPreview["action"] =>
  target === "rollback" ? "rollback" : target === "none" ? "unassign" : "assign";

/** What a typed key must equal for a live account: exactly the account's key, with no trimming and no case folding. */
export const typedMatches = (preview: AssignPreview, typed: string) => typed === preview.account;

/** Confirm: the preview is the one of this account and target, still unconfirmed, every gate passed and `ok` true,
 * nothing on its way, ended or refused, and a live account typed in full. */
export function canConfirm(preview: AssignPreview, ui: SwitchUi, accountKey: string, target: AssignTarget): boolean {
  return (
    preview.ok &&
    failedGates(preview).length === 0 &&
    preview.account === accountKey &&
    preview.action === actionOf(target) &&
    preview.confirmed === null &&
    !ui.confirming &&
    ui.done === null &&
    ui.failure === null &&
    (!needsTyping(preview) || typedMatches(preview, ui.typed))
  );
}

const refName = (ref: VersionRef | null, none: string) => (ref ? versionName(ref.strategy, ref.version) : none);

/** "crypto_core@2 to crypto_core@3". */
export const fromToText = (preview: AssignPreview) =>
  `${refName(preview.from, "No version")} to ${refName(preview.to, "no version")}`;

/** The dialog's title, which the address gives before the preview answers. */
export function switchTitle(accountKey: string, target: AssignTarget): string {
  if (target === "rollback") {
    return `Roll back ${accountKey}`;
  }
  if (target === "none") {
    return `Unassign ${accountKey}`;
  }
  return parseVersion(target) ? `Switch ${accountKey} to ${target}` : `Switch ${accountKey}`;
}

export const effectiveText = (preview: AssignPreview) => `the bar that closes at ${barTimeText(preview.effective_from)}`;

/** "binance:main runs crypto_core@1 from the bar that closes at 08 Dec 2026 07:00 ICT / 00:00 UTC." */
export function doneSentence(preview: AssignPreview): string {
  const runs = preview.to ? versionName(preview.to.strategy, preview.to.version) : "no version";
  return `${preview.account} runs ${runs} from ${effectiveText(preview)}.${preview.to ? "" : " Its positions stay as they are."}`;
}

/** "Paper stage and Sandbox stage". */
function listed(words: readonly string[]): string {
  return words.length < 2 ? (words[0] ?? "") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1] ?? ""}`;
}

/** Why Confirm is off, in words; null when a gate is not the reason. */
export function blockedText(preview: AssignPreview): string | null {
  const failed = failedGates(preview);
  if (failed.length === 0) {
    return preview.ok ? null : "Confirm is off: the preview did not pass.";
  }
  return `Confirm is off: ${listed(failed.map((gate) => gateName(gate.gate)))} did not pass.`;
}

export const gatesSummary = (preview: AssignPreview) =>
  `${preview.gates.length - failedGates(preview).length} of ${preview.gates.length} passed`;
