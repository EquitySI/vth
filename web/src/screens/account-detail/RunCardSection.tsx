import { useEffect, useRef, useState } from "react";
import type { LiveSlot, SlotMode } from "../../api/liveSlot";
import type { AccountHead, AccountSnapshot } from "../../design/contract/connectors";
import { Button, Dialog, Stack, Text } from "../../design/primitives";
import { limitLines } from "../connectors/format";
import { toErrorView, useResource } from "../shared/resource";
import { ChangeDialog } from "../switch-version/ChangeDialog";
import { slotSentence, type RunAccount } from "../switch-version/run";
import type { RunSlotClient } from "../switch-version/runClient";
import { RunCard } from "./RunCard";

// The container of the Run section: it reads `live slot`, runs Stop (asked first; `strategies unassign`, previewed then
// confirmed) and opens the change flow, which the address asks for (`run=change`). Roll back is the switch dialog's.

export interface RunCardSectionProps {
  api: RunSlotClient;
  head: AccountHead;
  snapshot: AccountSnapshot | null;
  now: () => string;
  /** The change flow is open (the address has `run=change`). */
  changing: boolean;
  onChanging: (open: boolean) => void;
  /** Roll back goes through the switch dialog, which shows the gates and the orders first. */
  onRollBack: () => void;
  /** A change or a stop was recorded: what else shows the account's version reads again. */
  onChanged?: (() => void) | undefined;
  /** Counts what changed the account (a switch, a status, a sign-in, a halt): each one reads the slot again. */
  switched?: number | undefined;
}

/** What the change flow reads of the account: the row the page has, its balances when they loaded, its limits in words, and
 * the modes that `live slot` allows. */
export function runAccountOf(head: AccountHead, snapshot: AccountSnapshot | null, modes?: SlotMode[]): RunAccount {
  return {
    key: head.key,
    environment: head.environment,
    halted: head.halted,
    currency: snapshot?.currency ?? head.caps_currency ?? "",
    cash: snapshot?.cash ?? "0",
    buying_power: snapshot?.buying_power ?? "0",
    limits: limitLines(head),
    modes,
  };
}

/** How often the slot is read again while the page is open: a signal of the last bar shows without a press. */
export const SLOT_MS = 30_000;

export function RunCardSection({ api, head, snapshot, now, changing, onChanging, onRollBack, onChanged, switched = 0 }: RunCardSectionProps) {
  const slot = useResource<LiveSlot>((signal) => api.slot(head.key, signal), { now, refreshMs: SLOT_MS });
  const { refresh } = slot;
  const seen = useRef(switched);
  useEffect(() => {
    if (seen.current !== switched) {
      seen.current = switched;
      refresh();
    }
  }, [switched, refresh]);
  // The last signal of the first read; one a later read brings is New.
  const firstSignal = useRef<string | null | undefined>(undefined);
  const signalAt = slot.state.data?.slot?.last_signal?.at ?? null;
  if (slot.state.data && firstSignal.current === undefined) {
    firstSignal.current = signalAt;
  }
  const fresh = firstSignal.current !== undefined && signalAt !== null && signalAt !== firstSignal.current;
  const [asking, setAsking] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [failure, setFailure] = useState<string | undefined>(undefined);

  const stop = () => {
    setAsking(false);
    setStopping(true);
    setFailure(undefined);
    return api.stop(head.key).then(
      () => {
        setStopping(false);
        slot.refresh();
        onChanged?.();
      },
      (error: unknown) => {
        setStopping(false);
        setFailure(toErrorView(error).message);
      },
    );
  };

  const running = slot.state.data?.slot ?? null;
  const later = slot.state.data?.sources.find((source) => source.source === "portfolio")?.reason ?? null;
  return (
    <>
      <RunCard
        account={head.key}
        slot={slot.state}
        fresh={fresh}
        stopping={stopping}
        failure={failure}
        onChange={() => onChanging(true)}
        onStop={() => setAsking(true)}
        onRollBack={onRollBack}
        onRetry={slot.retry}
      />
      {changing && !(running?.later ?? false) ? (
        <ChangeDialog
          api={api}
          account={runAccountOf(head, snapshot, slot.state.data?.modes)}
          now={now}
          laterReason={later}
          onClose={() => onChanging(false)}
          onAssigned={() => {
            slot.refresh();
            onChanged?.();
          }}
        />
      ) : null}
      {asking && running ? (
        <Dialog
          title={`Stop what runs on ${head.key}?`}
          icon="halt"
          tone="danger"
          focusFirstAction
          onClose={() => setAsking(false)}
          actions={
            <>
              <Button variant="secondary" label="Cancel" onPress={() => setAsking(false)} />
              <Button variant="danger" label="Stop" context={head.key} onPress={stop} />
            </>
          }
        >
          <Stack gap={3}>
            <Text weight="medium">{slotSentence(running)}</Text>
            <Text>This stops it at the next bar, and the slot is empty until you choose something else.</Text>
            <Text size="sm" tone="muted">Positions and open orders stay as they are. Cancelling orders at the PC still works.</Text>
          </Stack>
        </Dialog>
      ) : null}
    </>
  );
}
