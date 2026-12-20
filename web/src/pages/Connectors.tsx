import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { accountDetailApi, connectorsApi, ordersApi, signInApi } from "../api/connectors";
import { ListDetail, PaneProvider, SideBySide, Text, UpdatingMark, useDevice } from "../design/primitives";
import { AccountDetail } from "../screens/account-detail/AccountDetail";
import { Connectors as CenterScreen } from "../screens/connectors/Connectors";
import { SignInDialog } from "../screens/connectors/SignInDialog";
import { connectorVenuesApi } from "../screens/connectors/venues/api";
import { pluginInstallApi } from "../screens/shared/PluginInstalls";
import { createSwitchClient } from "../screens/switch-version/client";
import { createRunSlotClient } from "../screens/switch-version/runClient";
import { ORDER_ON_THE_PC } from "../screens/order-ticket/format";
import { OrderTicket } from "../screens/order-ticket/OrderTicket";
import { clientOrderId, dayOf } from "../screens/order-ticket/ticket";
import { NowProvider } from "../screens/shared/clock";
import { OpenOnPc } from "../screens/shared/OpenOnPc";

const now = () => new Date().toISOString();

/** The time "ago" is measured against: it moves on every minute while the page is open. */
function useMinute(): Date {
  const [minute, setMinute] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setMinute(new Date()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return minute;
}

/** The first order id of a ticket: its day and the second of that day, so a ticket opened later does not reuse an id the
 * service has already seen (one id, one order, ever: Spec 33 D9). The ticket counts up from it for the next orders. */
export function firstOrderId(at: string): string {
  const time = new Date(at);
  const seconds = time.getUTCHours() * 3600 + time.getUTCMinutes() * 60 + time.getUTCSeconds();
  return clientOrderId(dayOf(at), seconds + 1);
}

function OrderTicketRoute({ accountKey, navigate }: { accountKey: string; navigate: (to: string) => void }) {
  const { platform } = useDevice();
  const initial = useMemo(() => ({ symbol: "", side: "BUY" as const, type: "LIMIT" as const, qty: "", limit_price: null, client_order_id: firstOrderId(now()) }), []);
  if (platform === "app") {
    return <OpenOnPc title="Order ticket" why={ORDER_ON_THE_PC} onHome={() => navigate("/")} />;
  }
  return <OrderTicket key={accountKey} api={ordersApi} accountKey={accountKey} now={now} initial={initial} />;
}

/** Accounts (S-18), an account's detail with Halt (S-19), the order ticket (S-20) and the switch dialog (S-42). They are one
 * address: `/live/accounts` is the account center, `?account=<key>` opens the account (beside the list on a tablet), on the PC
 * `&ticket=1` puts the order ticket beside the account, and `&assign=crypto_core%403`, `assign=rollback` or `assign=none` opens
 * the switch dialog over it (Spec 16 section 13.2). A reload with `assign` previews again and confirms nothing.
 * `&connect=1` or `&health=1` (a row action of the list) runs Connect or the health check once as it opens, `?add=<venue>`
 * opens the Add connection dialog over the accounts, and
 * `&run=change` opens the change flow of the account's Run slot. */
export function Connectors() {
  const navigate = useNavigate();
  const [query] = useSearchParams();
  const { platform, widthClass } = useDevice();
  const [signingIn, setSigningIn] = useState<string | null>(null);
  /** Counts the sign-ins that finished: the account is read again from the start. */
  const [signedIn, setSignedIn] = useState(0);
  const minute = useMinute();
  const strategies = useMemo(() => createSwitchClient(), []);
  const runApi = useMemo(() => createRunSlotClient(strategies), [strategies]);
  const go = (address: string, options?: { replace?: boolean | undefined }) => navigate(address, options);
  const account = query.get("account");
  // `&connect=1` and `&health=1` (and the older `&start=connect|health`) run Connect or the health check once.
  const start = query.get("connect") === "1" ? "connect" : query.get("health") === "1" ? "health" : query.get("start");

  const center = (selected?: string, compact?: boolean) => (
    <CenterScreen
      api={connectorsApi}
      now={now}
      navigate={go}
      selected={selected}
      compact={compact}
      adding={query.get("add")}
      venuesApi={connectorVenuesApi}
      installs={pluginInstallApi}
    />
  );
  const detail = (key: string, back?: () => void, newOrder?: () => void) => (
    <AccountDetail
      key={`${key}-${signedIn}`}
      api={accountDetailApi}
      accountKey={key}
      now={now}
      onBack={back}
      onNewOrder={newOrder}
      onSignIn={() => setSigningIn(key)}
      strategies={strategies}
      assign={query.get("assign")}
      onAssign={(target) =>
        target === null ? go(`/live/accounts?account=${key}`, { replace: true }) : go(`/live/accounts?account=${key}&assign=${encodeURIComponent(target)}`)
      }
      onOpenStrategy={(name, version) => go(`/research/strategies/${encodeURIComponent(name)}?version=${version}`)}
      start={start === "connect" || start === "health" ? start : null}
      onStarted={() => go(`/live/accounts?account=${key}`, { replace: true })}
      runApi={runApi}
      changing={query.get("run") === "change"}
      onChanging={(open) => go(`/live/accounts?account=${key}${open ? "&run=change" : ""}`, { replace: !open })}
    />
  );

  let body;
  if (account === null || account === "") {
    body = center();
  } else if (platform === "pc") {
    const ticket = query.get("ticket") === "1";
    body = (
      <SideBySide
        main={ticket ? "second" : "first"}
        first={detail(account, () => go("/live/accounts"), () => go(`/live/accounts?account=${account}&ticket=1`))}
        second={ticket ? <OrderTicketRoute accountKey={account} navigate={go} /> : undefined}
      />
    );
  } else if (query.get("ticket") === "1") {
    body = <OrderTicketRoute accountKey={account} navigate={go} />;
  } else if (widthClass === "phone") {
    body = detail(account, () => go("/live/accounts"));
  } else {
    body = (
      <ListDetail
        widthClass={widthClass}
        list={<PaneProvider focused={false}>{center(account, true)}</PaneProvider>}
        detail={detail(account)}
        placeholder={<Text tone="muted">Choose an account.</Text>}
      />
    );
  }
  return (
    <NowProvider now={minute}>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      {body}
      {signingIn ? <SignInDialog api={signInApi} accountKey={signingIn} onSignedIn={() => setSignedIn((count) => count + 1)} onClose={() => setSigningIn(null)} /> : null}
    </NowProvider>
  );
}
