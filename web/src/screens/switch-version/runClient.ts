import { liveSlot, type LiveSlot, type SlotChoice, type SlotSource } from "../../api/liveSlot";
import type { AssignChoice, AssignPreview } from "../../design/contract/strategies";
import { asScreenError } from "../strategy-shared/client";
import { createSwitchClient, validAccount, type SwitchClient } from "./client";
import { apiError } from "../../design/contract/common";

// The calls of the Run slot: `live slot` reads what runs and the choices; a change is `strategies assign KEY NAME@V`
// (a preview, then `--confirm` with its id) and a stop `strategies unassign KEY` the same way. Nothing else changes
// what an account runs, and no call here skips a gate.

export interface RunSlotClient {
  slot: (account: string, signal?: AbortSignal) => Promise<LiveSlot>;
  choices: (account: string, source: SlotSource, query: string, signal?: AbortSignal) => Promise<SlotChoice[]>;
  /** The preview of running `ref` ("NAME@V") on the account; it changes nothing. A vth without the choice gets none. */
  preview: (account: string, ref: string, signal?: AbortSignal, choice?: AssignChoice) => Promise<AssignPreview>;
  /** Records the change of the preview `previewId`, with the same choice, when every gate still passes. */
  confirm: (account: string, ref: string, previewId: string, choice?: AssignChoice) => Promise<AssignPreview>;
  /** The stop: `strategies unassign KEY`, previewed then confirmed with that preview's id. */
  stop: (account: string) => Promise<AssignPreview>;
}

async function guard<T>(call: () => Promise<T>, command: string, signal?: AbortSignal): Promise<T> {
  try {
    signal?.throwIfAborted();
    return await call();
  } catch (error) {
    throw asScreenError(error, command);
  }
}

function checked(account: string): string {
  if (!validAccount(account)) {
    throw apiError("CONFIG_ERROR", `"${account}" is not an account key.`, { command: "live slot" });
  }
  return account;
}

export function createRunSlotClient(switches: SwitchClient = createSwitchClient()): RunSlotClient {
  return {
    slot: (account, signal) => guard(() => liveSlot(checked(account)), "live slot", signal),
    choices: (account, source, query, signal) => guard(async () => (await liveSlot(checked(account), source, query)).choices, "live slot", signal),
    preview: (account, ref, signal, choice) => switches.assignPreview(account, ref, signal, choice),
    confirm: (account, ref, previewId, choice) => switches.assignConfirm(account, ref, previewId, undefined, choice),
    stop: async (account) => {
      const preview = await switches.assignPreview(account, "none");
      return switches.assignConfirm(account, "none", preview.preview_id);
    },
  };
}
