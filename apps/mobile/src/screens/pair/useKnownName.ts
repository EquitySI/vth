import { useConnection } from "../../connection/provider";
import type { PairAddress } from "../../features/pair/link";
import { computerOf } from "../app-shell/computers";

/** What this device calls the computer it is already paired with at this address; null for a new one. */
export function useKnownName(target: PairAddress | null): string | null {
  const { computers, known } = useConnection();
  if (!target) {
    return null;
  }
  const id = known({ ...target, fp: target.fp ?? undefined });
  const row = computers.find((computer) => computer.id === id);
  return row ? computerOf(row).name : null;
}
