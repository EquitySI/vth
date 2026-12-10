import { useEffect, useReducer, useRef, useState } from "react";
import type { Instrument, OrderDraft, OrdersApi } from "../../design/contract/orders";
import { toErrorView, useResource } from "../shared/resource";
import { OrderTicketView } from "./OrderTicketView";
import {
  NO_LIVE,
  dayOf,
  exactMatch,
  initialTicket,
  liveAfter,
  openOrderOf,
  ordersAfterCancel,
  ordersAfterEvent,
  ordersAfterSend,
  ticketReducer,
  toDraft,
  canDryRun,
  blockOf,
  dryIsCurrent,
} from "./ticket";

// The container of S-20: loads the account and its open orders, each on its own, searches the instruments as the
// symbol is typed, runs the dry run, the send and the cancel, and applies what the PC reports while the ticket is
// open. It gets the API and the clock as props, so it never imports a mock.

export interface OrderTicketProps {
  api: OrdersApi;
  accountKey: string;
  now: () => string;
  /** The order the ticket opens with. */
  initial: OrderDraft;
}

export function OrderTicket({ api, accountKey, now, initial }: OrderTicketProps) {
  const [ui, dispatch] = useReducer(ticketReducer, undefined, () => initialTicket(initial, dayOf(now())));
  const [live, setLive] = useState(NO_LIVE);
  const [found, setFound] = useState<{ query: string; items: Instrument[] }>({ query: "", items: [] });
  // A send or a cancel is taken once. Two presses in the same moment reach the same render's handler, which still holds the
  // dialog open, so the first one marks the call here and the second finds it marked.
  const busy = useRef(false);

  const account = useResource((signal) => api.account(accountKey, signal), { now });
  const orders = useResource((signal) => api.openOrders(accountKey, signal), { now, isEmpty: (list) => list.length === 0 });
  const { patch: patchAccount, refresh: refreshAccount } = account;
  const { patch: patchOrders } = orders;

  useEffect(
    () =>
      api.subscribe(accountKey, (event) => {
        if (event.type === "status") {
          patchAccount(() => event.head);
        } else {
          patchOrders((list) => ordersAfterEvent(list, event));
        }
        setLive((earlier) => liveAfter(earlier, event));
      }),
    [api, accountKey, patchAccount, patchOrders],
  );

  const query = ui.fields.symbol.trim();
  useEffect(() => {
    if (query === "") {
      return undefined;
    }
    const controller = new AbortController();
    api.instruments(accountKey, query, controller.signal).then(
      (items) => setFound({ query, items }),
      () => undefined,
    );
    return () => controller.abort();
  }, [api, accountKey, query]);

  const suggestions = query !== "" && found.query === query ? found.items : [];
  const instrument = exactMatch(suggestions, ui.fields.symbol);
  const block = blockOf(account.state.data);

  const dryRun = () => {
    if (block !== null || !canDryRun(ui.fields) || ui.dry.phase === "running" || ui.sending !== null) {
      return;
    }
    const request = ui.dry.request + 1;
    dispatch({ type: "dryRun" });
    api.dryRun(accountKey, toDraft(ui)).then(
      (answer) => dispatch({ type: "dryRunDone", request, answer }),
      (error: unknown) => {
        dispatch({ type: "dryRunFailed", request, error: toErrorView(error) });
        refreshAccount();
      },
    );
  };

  const confirm = () => {
    const pending = ui.confirming;
    if (!pending || busy.current) {
      return;
    }
    if (pending.kind === "submit") {
      // Send exists only for a dry run that passed for exactly these values, and sends exactly the values it was made for.
      const checked = ui.dry.fields;
      if (block !== null || !dryIsCurrent(ui) || !ui.dry.answer?.dry_run.would_submit || checked === null) {
        return;
      }
      busy.current = true;
      dispatch({ type: "send" });
      const draft = toDraft({ fields: checked, clientOrderId: ui.clientOrderId });
      api.submit(accountKey, draft).then(
        (answer) => {
          busy.current = false;
          patchOrders((list) => ordersAfterSend(list, openOrderOf(checked, draft.client_order_id, answer)));
          dispatch({ type: "sent", answer });
        },
        (error: unknown) => {
          busy.current = false;
          const view = toErrorView(error);
          dispatch({ type: "refused", error: view });
          if (view.code === "CONNECTOR_HALTED" || view.code === "CONNECTOR_AUTH_REQUIRED") {
            refreshAccount();
          }
        },
      );
      return;
    }
    busy.current = true;
    dispatch({ type: "send" });
    api.cancel(accountKey, pending.id).then(
      (answer) => {
        busy.current = false;
        patchOrders((list) => ordersAfterCancel(list, pending.id));
        dispatch({ type: "cancelled", answer });
      },
      (error: unknown) => {
        busy.current = false;
        dispatch({ type: "cancelFailed", id: pending.id, error: toErrorView(error) });
      },
    );
  };

  return (
    <OrderTicketView
      accountKey={accountKey}
      account={account.state}
      orders={orders.state}
      ui={ui}
      suggestions={suggestions}
      searching={query !== "" && found.query !== query}
      instrument={instrument}
      live={live}
      onEdit={(field, value) => dispatch({ type: "edit", field, value })}
      onPick={(symbol) => dispatch({ type: "edit", field: "symbol", value: symbol })}
      onDryRun={dryRun}
      onAskSubmit={() => dispatch({ type: "ask" })}
      onAskCancel={(id) => dispatch({ type: "askCancel", id })}
      onDismiss={() => dispatch({ type: "dismiss" })}
      onConfirm={confirm}
      onAnother={() => dispatch({ type: "another" })}
      onCloseOutcome={() => dispatch({ type: "closeOutcome" })}
      onMoreOrders={() => dispatch({ type: "moreRows" })}
      onRetry={(blockName) => (blockName === "account" ? account.retry() : orders.retry())}
    />
  );
}
