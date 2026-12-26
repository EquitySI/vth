import { useState, type ReactNode } from "react";
import { haltedHead, needsSignIn, type LiveApi } from "../../api/live";
import { useActive } from "../shared/active";
import { nowIso, unpaired, useRefreshOnReturn } from "../runs/useResearch";
import { useResource } from "../shared/resource";
import { loadingState } from "../shared/state";
import { useHalt } from "../trading-shared/useHalt";
import { AccountDetailView } from "./AccountDetailView";
import { FILLS_PAGE, type AccountBlocks, type BlockName } from "./screen";

// The container of S-19: loads the account and its blocks, each on its own, and runs the halt. Each block is read when the
// screen opens and again when the person comes back to it; nothing polls. The balances, the orders, the fills and the
// drift ask the venue or its journal, so they are read only once the account's row says it has a session: an account in
// an account that needs a sign-in is never asked. Halt is the one write.

export interface AccountDetailProps {
  /** Null while no PC is paired. */
  api: LiveApi | null;
  accountKey: string;
  /** Back to the list. */
  onBack?: (() => void) | undefined;
  /** Where the account is, when more than one computer is paired: the Halt question names it. */
  computer?: string | undefined;
}

type VenueBlocks = Pick<AccountBlocks, "snapshot" | "orders" | "fills" | "drift">;

const WAITING: VenueBlocks = { snapshot: loadingState(), orders: loadingState(), fills: loadingState(), drift: loadingState() };

interface ReadsProps {
  api: LiveApi | null;
  accountKey: string;
  active: boolean;
  children: (reads: VenueBlocks, actions: { retry: (block: Exclude<BlockName, "doctor">) => void; moreFills: () => void; fillRows: number }) => ReactNode;
}

/** The reads that call the venue and its journal. */
function Reads({ api, accountKey, active, children }: ReadsProps) {
  const [fillRows, setFillRows] = useState(FILLS_PAGE);
  const needs = <T,>(read: (live: LiveApi, signal: AbortSignal) => Promise<T>) => (signal: AbortSignal) => (api ? read(api, signal) : unpaired());
  const snapshot = useResource(needs((live, signal) => live.snapshot(accountKey, signal)), { now: nowIso });
  const orders = useResource(needs((live, signal) => live.openOrders(accountKey, signal)), { now: nowIso, isEmpty: (list) => list.length === 0 });
  const fills = useResource(needs((live, signal) => live.fills(accountKey, fillRows, signal)), { now: nowIso, isEmpty: (list) => list.length === 0 });
  const drift = useResource(needs((live, signal) => live.drift(accountKey, signal)), { now: nowIso });
  useRefreshOnReturn(active, () => {
    snapshot.refresh();
    orders.refresh();
    fills.refresh();
    drift.refresh();
  });
  const retry = (block: Exclude<BlockName, "doctor">) => {
    switch (block) {
      case "snapshot":
        return snapshot.retry();
      case "orders":
        return orders.retry();
      case "fills":
        return fills.retry();
      case "drift":
        return drift.retry();
    }
  };
  return children(
    { snapshot: snapshot.state, orders: orders.state, fills: fills.state, drift: drift.state },
    {
      retry,
      fillRows,
      moreFills: () => {
        setFillRows((rows) => rows + FILLS_PAGE);
        fills.refresh();
      },
    },
  );
}

export function AccountDetail({ api, accountKey, onBack, computer }: AccountDetailProps) {
  const active = useActive();
  const [round, setRound] = useState(0);
  const head = useResource((signal) => (api ? api.head(accountKey, signal) : unpaired()), { now: nowIso });
  const doctor = useResource((signal) => (api ? api.doctor(accountKey, signal) : unpaired()), { now: nowIso });
  const { patch: patchHead } = head;
  const { refresh: refreshDoctor } = doctor;

  const halt = useHalt(api, {
    computer,
    onHalted: (_key, at) => {
      patchHead((account) => haltedHead(account, at));
      refreshDoctor();
    },
  });

  useRefreshOnReturn(active, () => {
    head.refresh();
    doctor.refresh();
  });

  const account = head.state.data;
  const readable = account !== null && !needsSignIn(account);

  const draw = (reads: VenueBlocks, retryBlock: (block: Exclude<BlockName, "doctor">) => void, moreFills: () => void, fillRows: number) => {
    const blocks: AccountBlocks = { head: head.state, doctor: doctor.state, ...reads };
    return (
      <AccountDetailView
        accountKey={accountKey}
        blocks={blocks}
        halt={halt}
        fillRows={fillRows}
        onBack={onBack}
        onMoreFills={moreFills}
        onRetry={(block) => {
          if (block === "head") {
            // The account itself did not load: so did what hangs on it, which is read again with it.
            head.retry();
            doctor.retry();
            setRound((count) => count + 1);
          } else if (block === "doctor") {
            doctor.retry();
          } else {
            retryBlock(block);
          }
        }}
      />
    );
  };

  if (!readable) {
    return draw(WAITING, () => undefined, () => undefined, FILLS_PAGE);
  }
  return (
    <Reads key={round} api={api} accountKey={accountKey} active={active}>
      {(reads, actions) => draw(reads, actions.retry, actions.moreFills, actions.fillRows)}
    </Reads>
  );
}
