import { useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { accountDetailApi, connectorsApi, keys as connectorKeys, ordersApi, signInApi } from "../api/connectors";
import { SideBySide, UpdatingMark } from "../design/primitives";
import { AccountDetail } from "../screens/account-detail/AccountDetail";
import { Connectors as CenterScreen } from "../screens/connectors/Connectors";
import { SignInDialog } from "../screens/connectors/SignInDialog";
import { connectorVenuesApi } from "../screens/connectors/venues/api";
import { pluginInstallApi } from "../screens/shared/PluginInstalls";
import { createSwitchClient } from "../screens/switch-version/client";
import { createRunSlotClient } from "../screens/switch-version/runClient";
import { OrderTicket } from "../screens/order-ticket/OrderTicket";
import { dayOf } from "../screens/order-ticket/ticket";
import { NowProvider } from "../screens/shared/clock";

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

/** The first order id of a ticket: its UTC day, 48 random bits and the number 1, so no two tickets share an id, also when
 * they open in the same moment (one id, one order, ever: Spec 33 D9). The ticket counts up from it for the next orders. */
export function firstOrderId(at: string): string {
  const bits = Array.from(crypto.getRandomValues(new Uint8Array(6)), (byte) => byte.toString(16).padStart(2, "0"));
  return `ui-${dayOf(at)}-${bits.join("")}-1`;
}

function OrderTicketRoute({ accountKey }: { accountKey: string }) {
  // Drawn once: the ticket keeps its id until its order was taken.
  const [initial] = useState(() => ({ symbol: "", side: "BUY" as const, type: "LIMIT" as const, qty: "", limit_price: null, client_order_id: firstOrderId(now()) }));
  return <OrderTicket api={ordersApi} accountKey={accountKey} now={now} initial={initial} />;
}

/** Accounts (S-18), an account's detail with Halt (S-19), the order ticket (S-20) and the switch dialog (S-42). They are one
 * address: `/live/accounts` is the account center, `?account=<key>` opens the account,
 * `&ticket=1` puts the order ticket beside the account, and `&assign=crypto_core%403`, `assign=rollback` or `assign=none` opens
 * the switch dialog over it (Spec 16 section 13.2). A reload with `assign` previews again and confirms nothing.
 * `&connect=1` or `&health=1` (a row action of the list) runs Connect or the health check once as it opens, `?add=<venue>`
 * opens the Add connection dialog over the accounts, and
 * `&run=change` opens the change flow of the account's Run slot. */
export function Connectors() {
  const navigate = useNavigate();
  const [query] = useSearchParams();
  const client = useQueryClient();
  /** An account changed here: what the shell counts (accounts to sign in to, accounts that trade) is read again at once. */
  const accountChanged = () => void client.invalidateQueries({ queryKey: connectorKeys.accounts() });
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

  const detail = (key: string) => (
    <AccountDetail
      key={`${key}-${signedIn}`}
      api={accountDetailApi}
      accountKey={key}
      now={now}
      onBack={() => go("/live/accounts")}
      onNewOrder={() => go(`/live/accounts?account=${key}&ticket=1`)}
      onSignIn={() => setSigningIn(key)}
      onChanged={accountChanged}
      onRemoved={() => go("/live/accounts", { replace: true })}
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

  const ticket = query.get("ticket") === "1";
  return (
    <NowProvider now={minute}>
      {/* The shell does not mount the mark yet; a read again that keeps the data says "Updating" here. */}
      <UpdatingMark />
      {account ? (
        <SideBySide main={ticket ? "second" : "first"} first={detail(account)} second={ticket ? <OrderTicketRoute key={account} accountKey={account} /> : undefined} />
      ) : (
        <CenterScreen api={connectorsApi} now={now} navigate={go} adding={query.get("add")} venuesApi={connectorVenuesApi} installs={pluginInstallApi} onChanged={accountChanged} />
      )}
      {signingIn ? (
        <SignInDialog
          api={signInApi}
          accountKey={signingIn}
          onSignedIn={() => {
            setSignedIn((count) => count + 1);
            accountChanged();
          }}
          onClose={() => setSigningIn(null)}
        />
      ) : null}
    </NowProvider>
  );
}
