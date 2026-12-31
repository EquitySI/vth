import { connectorsApi } from "../../api/connectors";
import { strategiesAssign, strategiesAssignConfirm, strategiesHistory, strategiesList, strategiesShow } from "../../api/strategies";
import { apiError } from "../../design/contract/common";
import type { AssignChoice, AssignHistory, AssignPreview, StrategiesApi, StrategiesView, StrategyAccount, StrategyShow } from "../../design/contract/strategies";
import { asScreenError } from "../strategy-shared/client";

// The design's calls of the switch (`StrategiesApi.assignPreview`, `assignConfirm`, `history`, `list`, `show`) over the
// commands of `web/src/api/strategies.ts`. Every answer is the command's own document; nothing is computed here.

/** The calls the account detail, the switch dialog and the strategy detail's runs view send for a version. */
export type SwitchClient = Pick<StrategiesApi, "assignPreview" | "assignConfirm" | "history" | "list" | "show">;

async function guard<T>(call: () => Promise<T>, command: string, signal?: AbortSignal): Promise<T> {
  try {
    signal?.throwIfAborted();
    return await call();
  } catch (error) {
    throw asScreenError(error, command);
  }
}

/** The address is data a person can edit: only a version, "rollback" or "none" becomes a command, and an account is a key
 * ("connector:account") that no option can be mistaken for. */
export const validTarget = (target: string) => target === "rollback" || target === "none" || /^[A-Za-z0-9][\w.-]*@[1-9]\d*$/.test(target);
export const validAccount = (key: string) => /^[A-Za-z0-9][\w.-]*:[\w.-]+$/.test(key);

/** A symbol comes from the PC's own list; one that an option could be mistaken for never becomes a command. */
export const validChoice = (choice: AssignChoice | undefined) =>
  choice === undefined || ((choice.mode === "paper" || choice.mode === "live") && (choice.symbol === null || /^[A-Za-z0-9][^\s]*$/.test(choice.symbol)));

function checked(account: string, target: string, command: string, choice?: AssignChoice) {
  if (!validChoice(choice)) {
    throw apiError("STRATEGY_INVALID", `"${choice?.symbol ?? ""}" is not a symbol.`, { command });
  }
  if (!validAccount(account) || !validTarget(target)) {
    throw apiError("STRATEGY_INVALID", `"${account}" with "${target}" is not an account and a version, "rollback" or "none".`, { command });
  }
}

const commandOf = (target: string) => (target === "none" ? "strategies unassign" : "strategies assign");

export function createSwitchClient(): SwitchClient {
  return {
    assignPreview: (account, target, signal, choice): Promise<AssignPreview> =>
      guard(() => {
        checked(account, target, commandOf(target), choice);
        return strategiesAssign(account, target, choice);
      }, commandOf(target), signal),
    assignConfirm: (account, target, previewId, signal, choice): Promise<AssignPreview> =>
      guard(() => {
        checked(account, target, commandOf(target), choice);
        return strategiesAssignConfirm(account, target, previewId, choice);
      }, commandOf(target), signal),
    history: (account, limit, signal): Promise<AssignHistory> => guard(() => strategiesHistory(account, limit ?? 50), "strategies history", signal),
    list: (signal): Promise<StrategiesView> => guard(() => strategiesList(), "strategies list", signal),
    show: (name, version, signal): Promise<StrategyShow> => guard(() => strategiesShow(name, version), "strategies show", signal),
  };
}

/** Whether `connectors accounts` says the account is halted: the dialog says nothing is sent until it is resumed. */
export async function accountHalted(key: string, signal?: AbortSignal): Promise<boolean> {
  signal?.throwIfAborted();
  const rows = await connectorsApi.accounts();
  return rows.find((row) => row.key === key)?.halted ?? false;
}

/** The accounts of `connectors accounts` as the strategy detail's Switch menu reads them: a key, its mode, whether it is
 * halted and the version it runs. The menu only opens the dialog; the dialog previews and confirms. */
export async function strategyAccounts(signal?: AbortSignal): Promise<StrategyAccount[]> {
  signal?.throwIfAborted();
  const rows = await connectorsApi.accounts();
  return rows.map((row) => ({ key: row.key, environment: row.environment, halted: row.halted, strategy: row.strategy ?? null }));
}
