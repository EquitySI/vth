import { useEffect, useReducer, useRef, useState } from "react";
import { HaltSheet } from "../../components/halt/HaltSheet";
import type { AccountDetailApi } from "../../design/contract/connectors";
import { isDemoAccount } from "../../design/contract/liveSession";
import type { AssignTarget } from "../../design/contract/strategies";
import { connectApi, type ConnectApi, type ConnectOutcome } from "../connectors/connect";
import { RemoveAccount } from "../connectors/RemoveAccount";
import { toErrorView, useResource } from "../shared/resource";
import { versionName } from "../strategy-shared/words";
import type { SwitchClient } from "../switch-version/client";
import type { RunSlotClient } from "../switch-version/runClient";
import { SwitchDialog } from "../switch-version/SwitchDialog";
import { AccountDetailView } from "./AccountDetailView";
import { doctorSteps as streamDoctor, type DoctorSteps } from "./doctorSteps";
import { RunCardSection } from "./RunCardSection";
import { SessionCard } from "./SessionCard";
import {
  FILLS_PAGE,
  HISTORY_ROWS,
  NO_LIVE,
  accountReducer,
  fillsAfter,
  initialAccountUi,
  liveAfter,
  liveWithFills,
  ordersAfter,
  type AccountBlocks,
  type BlockName,
  type RunningMembers,
} from "./screen";
import { readTime, useFollow, useFollowed } from "./useFollow";

// The container of S-19: loads the account and its five blocks, each on its own, applies what the PC
// reports while the page is open, reads the account again as it changes (`useFollow`), and runs the halt flow.
// It gets the API and the clock as props, so it never imports a mock.

export interface AccountDetailProps {
  api: AccountDetailApi;
  accountKey: string;
  now: () => string;
  /** Back to the list. */
  onBack?: (() => void) | undefined;
  /** Opens the order ticket (S-20) beside the account. */
  onNewOrder?: (() => void) | undefined;
  /** Opens the sign-in dialog of this account: the venue's own steps, typed there. */
  onSignIn?: (() => void) | undefined;
  /** The account signed in, was halted, resumed or removed here: what counts the accounts elsewhere reads them again. */
  onChanged?: (() => void) | undefined;
  /** The account was removed (offered only once its connector is gone): the page goes back to the list. */
  onRemoved?: (() => void) | undefined;
  /** The strategy commands: the version's members, the history and the switch. */
  strategies: SwitchClient;
  /** The `assign` of the address: the switch dialog is open over the account. */
  assign?: AssignTarget | null | undefined;
  /** Opens the switch dialog for a target, or closes it with null: the address changes. */
  onAssign: (target: AssignTarget | null) => void;
  onOpenStrategy?: ((name: string, version: number) => void) | undefined;
  /** Connect and its code: `connectors auth KEY` with the stored credentials. */
  connect?: ConnectApi | undefined;
  /** The health check with its steps ("k of n done"): `connectors doctor KEY` as a stream. */
  doctorSteps?: DoctorSteps | undefined;
  /** The address asks to start Connect or a health check as the page opens (`&connect=1`, `&health=1`): it runs
   * once. */
  start?: "connect" | "health" | null | undefined;
  /** The start was run: the address drops it, so a reload does not run it again. */
  onStarted?: (() => void) | undefined;
  /** What the account runs (the Run slot, `live slot`); left out, the Strategy block is drawn instead. */
  runApi?: RunSlotClient | undefined;
  /** The `run=change` of the address: the change flow is open over the account. */
  changing?: boolean | undefined;
  onChanging?: ((open: boolean) => void) | undefined;
}

export function AccountDetail(props: AccountDetailProps) {
  const { api, accountKey, now, onBack, onNewOrder, onSignIn, onChanged, onRemoved, strategies, assign, onAssign, onOpenStrategy, connect = connectApi, start, onStarted, runApi, changing = false, onChanging, doctorSteps = streamDoctor } = props;
  const [ui, dispatch] = useReducer(accountReducer, FILLS_PAGE, initialAccountUi);
  const [removing, setRemoving] = useState(false);
  const [live, setLive] = useState(NO_LIVE);
  /** Counts what changes the account (a switch, a stop, a status the PC reported, a sign-in, a halt): the Run card reads its
   * slot again on each, and the session's card its session. */
  const [switched, setSwitched] = useState(0);
  const readRunAgain = () => setSwitched((count) => count + 1);
  /** Counts the changes the Run card made itself: it has read its slot, the session's card has not read its session. */
  const [runChanged, setRunChanged] = useState(0);

  const head = useFollowed((signal) => api.head(accountKey, signal), { now });
  const snapshot = useFollowed((signal) => api.snapshot(accountKey, signal), { now });
  const orders = useFollowed((signal) => api.openOrders(accountKey, signal), { now, isEmpty: (list) => list.length === 0 });
  const fills = useFollowed((signal) => api.fills(accountKey, ui.fillRows, signal), { now, isEmpty: (list) => list.length === 0 });
  const doctor = useResource((signal) => api.doctor(accountKey, signal), { now });
  const drift = useFollowed((signal) => api.drift(accountKey, signal).then((report) => ({ report })), { now });
  const history = useResource((signal) => strategies.history(accountKey, HISTORY_ROWS, signal).then((answer) => answer.items), { now, isEmpty: (list) => list.length === 0 });
  const choices = useResource((signal) => strategies.list(signal).then((view) => view.items), { now });
  const active = head.state.data?.strategy?.active ?? null;
  const ref = active ? versionName(active.name, active.version) : null;
  const members = useResource<RunningMembers>(
    (signal) =>
      active
        ? strategies.show(active.name, active.version, signal).then((show) => ({ ref: ref ?? "", members: show.version.members }))
        : Promise.resolve({ ref: "", members: [] }),
    { now },
  );
  const { retry: loadMembers } = members;
  useEffect(() => {
    // The account's row says which version: its members are read once it has answered, and again after a change.
    if (ref !== null) {
      loadMembers();
    }
  }, [ref, loadMembers]);
  const { patch: patchHead } = head;
  const { patch: patchSnapshot } = snapshot;
  const { patch: patchOrders } = orders;
  const { patch: patchFills, refresh: refreshFills } = fills;
  const { patch: patchDrift } = drift;
  const { refresh: refreshDoctor } = doctor;
  const [checkedAt, setCheckedAt] = useState<string | null>(null);

  useEffect(
    () =>
      api.subscribe(accountKey, (event) => {
        if (event.type === "status") {
          patchHead(() => event.head);
          refreshDoctor();
          refreshFills();
          setSwitched((count) => count + 1);
          return;
        }
        patchSnapshot(() => event.snapshot);
        patchOrders((list) => ordersAfter(list, event));
        patchFills((list) => fillsAfter(list, event));
        patchDrift(() => ({ report: event.drift }));
        setLive((earlier) => liveAfter(earlier, event));
      }),
    [api, accountKey, patchHead, patchSnapshot, patchOrders, patchFills, patchDrift, refreshDoctor, refreshFills],
  );

  const account = head.state.data;
  const readable = account === null ? null : !account.unavailable && account.session.present;
  useFollow({
    api,
    accountKey,
    readable,
    read: (part) => Promise.all(part === "account" ? [head.reread(), snapshot.reread()] : [orders.reread(), fills.reread(), drift.reread()]),
  });

  // A fill a later read found (a refresh, a sign-in, a status the PC reported) is New, with its notice. The first read is
  // what the account had: nothing in it is new, and nor is an older fill that More fills brought in.
  const seenFills = useRef<{ ids: Set<string>; newest: number } | null>(null);
  const fillRows = fills.state.data;
  useEffect(() => {
    if (fillRows === null) {
      return;
    }
    const seen = seenFills.current;
    const times = fillRows.map((fill) => Date.parse(fill.at)).filter((time) => Number.isFinite(time));
    seenFills.current = { ids: new Set([...(seen?.ids ?? []), ...fillRows.map((fill) => fill.fill_id)]), newest: Math.max(seen?.newest ?? 0, ...times) };
    if (seen !== null) {
      setLive((earlier) => liveWithFills(earlier, fillRows.filter((fill) => !seen.ids.has(fill.fill_id) && Date.parse(fill.at) >= seen.newest)));
    }
  }, [fillRows]);

  const blocks: AccountBlocks = {
    head: head.state,
    snapshot: snapshot.state,
    orders: orders.state,
    fills: fills.state,
    doctor: checkedAt === null ? doctor.state : { ...doctor.state, fetched_at: checkedAt },
    drift: drift.state,
  };

  /** Signed in: the account and what hangs on its session are read again. */
  const connected = () => {
    dispatch({ type: "connected" });
    onChanged?.();
    head.refresh();
    readRunAgain();
    snapshot.retry();
    orders.retry();
    fills.retry();
    drift.retry();
    refreshDoctor();
  };
  const settle = (outcome: ConnectOutcome) => (outcome.kind === "connected" ? connected() : dispatch({ type: "asked", challenge: outcome.challenge }));
  const startConnect = () => {
    if (ui.connect?.phase === "connecting" || ui.connect?.phase === "code") {
      return;
    }
    dispatch({ type: "connecting" });
    connect.connect(accountKey).then(settle, (error: unknown) => dispatch({ type: "connectFailed", error: toErrorView(error) }));
  };
  const entry = ui.connect?.phase === "code" ? ui.connect.entry : null;
  const verify = () => {
    if (entry === null || entry.busy !== null) {
      return;
    }
    dispatch({ type: "code", action: { type: "verifying" } });
    connect.verify(accountKey, entry).then(settle, (error: unknown) => dispatch({ type: "code", action: { type: "refused", error: toErrorView(error) } }));
  };
  const resend = () => {
    if (entry === null || entry.busy !== null) {
      return;
    }
    dispatch({ type: "code", action: { type: "resending" } });
    connect.resend(accountKey, entry).then(
      (challenge) => dispatch({ type: "code", action: { type: "sent", challenge } }),
      (error: unknown) => dispatch({ type: "code", action: { type: "refused", error: toErrorView(error) } }),
    );
  };
  const runHealth = () => {
    if (ui.health.phase === "checking") {
      return;
    }
    dispatch({ type: "healthStart" });
    doctorSteps(accountKey, (done, total) => dispatch({ type: "healthStep", done, total })).then(
      (checks) => {
        doctor.patch(() => checks);
        setCheckedAt(now());
        dispatch({ type: "healthDone" });
      },
      (error: unknown) => dispatch({ type: "healthFailed", error: toErrorView(error) }),
    );
  };

  // `&connect=1` or `&health=1` from the list's row: run once the account has answered, then drop it.
  const started = useRef(false);
  const loaded = head.state.data !== null;
  useEffect(() => {
    if (!start || !loaded || started.current) {
      return;
    }
    started.current = true;
    if (start === "connect") {
      startConnect();
    } else {
      runHealth();
    }
    onStarted?.();
  });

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
        history.retry();
        choices.retry();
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
      case "history":
        return history.retry();
      case "members":
        return members.retry();
      case "choices":
        return choices.retry();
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
        onChanged?.();
        refreshDoctor();
        readRunAgain();
        dispatch({ type: "sent" });
      },
      (error: unknown) => dispatch({ type: "failed", error: toErrorView(error) }),
    );
  };

  return (
    <AccountDetailView
      accountKey={accountKey}
      blocks={blocks}
      // An account that is not read has no other time than its own.
      time={head.state.fetched_at === null ? null : readTime(readable ? [head, snapshot, orders, fills, drift] : [head])}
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
      onSignIn={onSignIn}
      onConnect={startConnect}
      onRemove={() => setRemoving(true)}
      onWay={(way) => dispatch({ type: "code", action: { type: "way", way } })}
      onCode={(value) => dispatch({ type: "code", action: { type: "code", value } })}
      onResend={resend}
      onVerify={verify}
      onCloseConnect={() => dispatch({ type: "closeConnect" })}
      onRunHealth={runHealth}
      versions={{ history: history.state, members: members.state, choices: choices.state }}
      onSwitch={onAssign}
      onOpenStrategy={onOpenStrategy}
      run={
        runApi && head.state.data && !head.state.data.unavailable ? (
          <RunCardSection
            api={runApi}
            head={head.state.data}
            snapshot={snapshot.state.data}
            now={now}
            changing={changing}
            onChanging={(open) => onChanging?.(open)}
            onRollBack={() => onAssign("rollback")}
            switched={switched}
            onChanged={() => {
              head.refresh();
              history.refresh();
              setRunChanged((count) => count + 1);
            }}
          />
        ) : undefined
      }
      session={isDemoAccount(accountKey) && !head.state.data?.unavailable ? <SessionCard account={accountKey} now={now} onSignIn={onSignIn} changed={switched + runChanged} /> : undefined}
      dialog={
        removing ? (
          <RemoveAccount account={accountKey} onRemoved={() => {
              onChanged?.();
              (onRemoved ?? onBack)?.();
            }} onClose={() => setRemoving(false)} />
        ) : assign ? (
          <SwitchDialog
            api={strategies}
            accountKey={accountKey}
            target={assign}
            halted={head.state.data?.halted}
            onClose={() => onAssign(null)}
            onSwitched={() => {
              head.refresh();
              history.refresh();
              readRunAgain();
            }}
          />
        ) : ui.confirming === "halt" ? (
          <HaltSheet
            account={accountKey}
            environment={head.state.data?.environment}
            version={ref}
            openOrders={orders.state.data?.length}
            onDone={(answer) => {
              if (answer) {
                patchHead(() => answer);
                onChanged?.();
                refreshDoctor();
                readRunAgain();
              }
              dispatch({ type: "cancel" });
            }}
          />
        ) : null
      }
    />
  );
}
