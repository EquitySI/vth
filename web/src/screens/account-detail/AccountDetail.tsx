import { useEffect, useReducer, useState } from "react";
import { HaltSheet } from "../../components/halt/HaltSheet";
import type { AccountDetailApi } from "../../design/contract/connectors";
import { useDevice } from "../../design/primitives";
import { toErrorView, useResource } from "../shared/resource";
import { AccountDetailView } from "./AccountDetailView";
import {
  APP_FILLS_PAGE,
  FILLS_PAGE,
  NO_LIVE,
  accountReducer,
  fillsAfter,
  initialAccountUi,
  liveAfter,
  ordersAfter,
  type AccountBlocks,
  type BlockName,
} from "./screen";

// The container of S-19: loads the account and its five blocks, each on its own, applies what the PC
// reports while the page is open, and runs the halt flow. It gets the API and the clock as props, so it
// never imports a mock.

export interface AccountDetailProps {
  api: AccountDetailApi;
  accountKey: string;
  now: () => string;
  /** Back to the list; left out when the list is beside the account (a tablet). */
  onBack?: (() => void) | undefined;
  /** Opens the order ticket (S-20) beside the account; given on the PC only. */
  onNewOrder?: (() => void) | undefined;
  /** Opens the sign-in dialog of this account (PC only): the venue's own steps, typed there. */
  onSignIn?: (() => void) | undefined;
}

export function AccountDetail({ api, accountKey, now, onBack, onNewOrder, onSignIn }: AccountDetailProps) {
  const { platform } = useDevice();
  const [ui, dispatch] = useReducer(accountReducer, platform === "app" ? APP_FILLS_PAGE : FILLS_PAGE, initialAccountUi);
  const [live, setLive] = useState(NO_LIVE);

  const head = useResource((signal) => api.head(accountKey, signal), { now });
  const snapshot = useResource((signal) => api.snapshot(accountKey, signal), { now });
  const orders = useResource((signal) => api.openOrders(accountKey, signal), { now, isEmpty: (list) => list.length === 0 });
  const fills = useResource((signal) => api.fills(accountKey, ui.fillRows, signal), { now, isEmpty: (list) => list.length === 0 });
  const doctor = useResource((signal) => api.doctor(accountKey, signal), { now });
  const drift = useResource((signal) => api.drift(accountKey, signal), { now });
  const { patch: patchHead } = head;
  const { patch: patchSnapshot } = snapshot;
  const { patch: patchOrders } = orders;
  const { patch: patchFills } = fills;
  const { patch: patchDrift } = drift;
  const { refresh: refreshDoctor } = doctor;

  useEffect(
    () =>
      api.subscribe(accountKey, (event) => {
        if (event.type === "status") {
          patchHead(() => event.head);
          refreshDoctor();
          return;
        }
        patchSnapshot(() => event.snapshot);
        patchOrders((list) => ordersAfter(list, event));
        patchFills((list) => fillsAfter(list, event));
        patchDrift(() => event.drift);
        setLive((earlier) => liveAfter(earlier, event));
      }),
    [api, accountKey, patchHead, patchSnapshot, patchOrders, patchFills, patchDrift, refreshDoctor],
  );

  const blocks: AccountBlocks = {
    head: head.state,
    snapshot: snapshot.state,
    orders: orders.state,
    fills: fills.state,
    doctor: doctor.state,
    drift: drift.state,
  };

  const retry = (block: BlockName | "head") => {
    switch (block) {
      case "head":
        // The account itself did not load: so did what hangs on it, which is read again with it.
        head.retry();
        snapshot.retry();
        orders.retry();
        fills.retry();
        doctor.retry();
        drift.retry();
        return;
      case "snapshot":
        return snapshot.retry();
      case "orders":
        return orders.retry();
      case "fills":
        return fills.retry();
      case "doctor":
        return doctor.retry();
      case "drift":
        return drift.retry();
    }
  };

  const send = () => {
    // Resume is asked here; Halt is the shared sheet's own (`components/halt`).
    if (ui.confirming !== "resume") {
      return;
    }
    dispatch({ type: "send" });
    api.resume(accountKey).then(
      (account) => {
        patchHead(() => account);
        refreshDoctor();
        dispatch({ type: "sent" });
      },
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <AccountDetailView
      accountKey={accountKey}
      blocks={blocks}
      ui={ui}
      live={live}
      onBack={onBack}
      onRetry={retry}
      onMoreFills={() => {
        dispatch({ type: "moreFills" });
        fills.refresh();
      }}
      onAsk={(action) => dispatch({ type: "ask", action })}
      onCancel={() => dispatch({ type: "cancel" })}
      onConfirm={send}
      onNewOrder={onNewOrder}
      onSignIn={platform === "pc" ? onSignIn : undefined}
      dialog={
        ui.confirming === "halt" ? (
          <HaltSheet
            account={accountKey}
            environment={head.state.data?.environment}
            onDone={(answer) => {
              if (answer) {
                patchHead(() => answer);
                refreshDoctor();
              }
              dispatch({ type: "cancel" });
            }}
          />
        ) : null
      }
    />
  );
}
