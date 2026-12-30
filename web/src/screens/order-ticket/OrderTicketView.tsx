import type { ScreenState } from "../../design/contract/common";
import type { AccountHead, OpenOrder } from "../../design/contract/connectors";
import type { Instrument } from "../../design/contract/orders";
import { Card, Columns, Notice, Screen, Skeleton, Stack, Text } from "../../design/primitives";
import { ModeBadge, StatusBadge } from "../connectors/badges";
import { amount, sideWord } from "../account-detail/format";
import { formatClock } from "../shared/format";
import { CancelDialog, SubmitDialog } from "./Confirm";
import { DryRunCard } from "./DryRunCard";
import { modeLine } from "./format";
import { IdUsed } from "./IdUsed";
import type { OpenOrdersView } from "./openOrders";
import { OpenOrdersCard } from "./OpenOrdersCard";
import { OrderForm } from "./OrderForm";
import { OutcomeCard } from "./OutcomeCard";
import { blockOf, submitGate, tradingOff, usedId, type FieldName, type TicketLive, type TicketUi } from "./ticket";
import type { SymbolSearch } from "./useSymbols";

// S-20: the Order ticket (Spec 16 section 18.20), a pane of /connectors?account=<key> on the PC. A pure view of
// the account, its open orders and what the person has written. It is a money path: the account's mode is in the
// title, in a notice at the top, in both confirmations and in the result, and Submit asks before anything is sent.

export interface OrderTicketViewProps {
  accountKey: string;
  account: ScreenState<AccountHead>;
  orders: OpenOrdersView;
  ui: TicketUi;
  /** The instruments that match what is typed in Symbol, and the one it names exactly. */
  search: SymbolSearch;
  instrument: Instrument | null;
  live: TicketLive;
  onEdit: (field: FieldName, value: string) => void;
  onPick: (symbol: string) => void;
  onSearchAgain: () => void;
  onDryRun: () => void;
  onAskSubmit: () => void;
  onAskCancel: (order: OpenOrder) => void;
  onDismiss: () => void;
  onConfirm: () => void;
  onAnother: () => void;
  onCloseOutcome: () => void;
  onMoreOrders: () => void;
  onRetry: (block: "account" | "orders") => void;
}

function ModeNotice({ account }: { account: AccountHead }) {
  const live = account.environment === "LIVE";
  return live ? (
    <Notice tone="warning" icon="zap" title={modeLine("LIVE")}>
      {`Orders sent from this ticket are real orders on ${account.connector_name}. Submit asks you to confirm before anything is sent.`}
    </Notice>
  ) : (
    <Notice tone="info" icon="flask" title={modeLine("SANDBOX")}>
      {`Orders sent from this ticket go to the test environment of ${account.connector_name}. No real money moves. Submit asks you to confirm before anything is sent.`}
    </Notice>
  );
}

function GateNotices({ account, live }: { account: AccountHead; live: TicketLive }) {
  const block = blockOf(account);
  if (block === "halted") {
    return (
      <Notice tone="danger" icon="halt" title={`${account.key} is halted: this ticket sends nothing`}>
        {`${live.haltedFromElsewhere ? "It was halted from another device while the ticket was open. " : ""}New orders are refused until someone resumes it at the PC (Accounts, ${account.key}, Resume). The form is off, and so is the dry run. You can still cancel an open order below.`}
      </Notice>
    );
  }
  if (block === "no-session") {
    return (
      <Notice tone="warning" icon="lock" title={`${account.key} has no session: this ticket sends nothing`}>
        {`Sign in at the PC with vth connectors auth ${account.key}. The keys are typed there and never pass through this page. Until then the form and the dry run are off.`}
      </Notice>
    );
  }
  if (tradingOff(account)) {
    return (
      <Notice tone="warning" icon="lock" title={`Trading is not enabled on ${account.key}`}>
        {`You can run the dry run, but a real order is refused until trading is enabled at the PC with its limits: vth connectors enable ${account.key} --live --max-order-value N --caps-currency ${account.caps_currency ?? "CUR"}.`}
      </Notice>
    );
  }
  return null;
}

function Loading({ slow }: { slow: boolean }) {
  return (
    <>
      <Card title="New order">
        <Skeleton label="Loading the order ticket" shape="rows" rows={6} slow={slow} />
      </Card>
      <Card title="Open orders">
        <Skeleton label="Loading the open orders" shape="table" rows={3} slow={slow} />
      </Card>
    </>
  );
}

export function OrderTicketView(props: OrderTicketViewProps) {
  const { accountKey, account: head, orders, ui, live } = props;
  const account = head.data;
  if (head.status === "error" || (head.status !== "loading" && account === null)) {
    return (
      <Screen title="Order ticket" subtitle={accountKey}>
        <Notice tone="danger" title="The account did not load, so the ticket is off" action={{ label: "Try again", onPress: () => props.onRetry("account") }}>
          {`${head.error?.message ?? "The account did not answer."} Nothing was sent.`}
        </Notice>
      </Screen>
    );
  }
  const block = blockOf(account);
  const gate = submitGate(ui, account);
  const quote = props.instrument?.quote ?? ui.dry.answer?.dry_run.risk.currency ?? account?.caps_currency ?? null;
  const asked = ui.confirming;
  const used = usedId(ui);
  return (
    <Screen
      title="Order ticket"
      subtitle={account ? `${accountKey}, ${modeLine(account.environment)}` : accountKey}
      aside={
        account ? (
          <Stack direction="row" gap={2} align="center" wrap>
            <ModeBadge environment={account.environment} />
            <StatusBadge status={account.status} announce />
          </Stack>
        ) : undefined
      }
    >
      {head.stale && head.error ? (
        <Notice tone="warning" title="The account could not be refreshed" action={{ label: "Try again", onPress: () => props.onRetry("account") }}>
          {head.error.message}
        </Notice>
      ) : null}
      {account ? <ModeNotice account={account} /> : null}
      {account ? <GateNotices account={account} live={live} /> : null}
      {live.fills.map((fill) => (
        <Notice key={fill.fill_id} tone="info" title={`${sideWord(fill.side)} order on ${fill.symbol} filled at ${amount(fill.price)}`}>
          {`${amount(fill.qty)} ${fill.symbol} filled. The order left the open orders below.`}
        </Notice>
      ))}
      {account === null ? (
        <Loading slow={head.slow} />
      ) : (
        <>
          <Columns
            ratio="1:1"
            main={
              <OrderForm
                account={account}
                ui={ui}
                search={props.search}
                instrument={props.instrument}
                blocked={block !== null}
                gate={gate}
                onEdit={props.onEdit}
                onPick={props.onPick}
                onSearchAgain={props.onSearchAgain}
                onDryRun={props.onDryRun}
                onAskSubmit={props.onAskSubmit}
              />
            }
            side={
              <>
                {ui.outcome ? <OutcomeCard outcome={ui.outcome} account={account} orders={orders} clientOrderId={ui.clientOrderId} onAnother={props.onAnother} onClose={props.onCloseOutcome} /> : null}
                {ui.sending?.kind === "submit" ? (
                  <Card title={account.environment === "LIVE" ? "Sending the real order..." : "Sending the test order..."}>
                    <Skeleton label="Sending the order" shape="rows" rows={2} />
                    <Text size="sm" tone="muted">The service checks every limit again, writes its audit row and then sends. Do not send it twice: the same id never sends two orders.</Text>
                  </Card>
                ) : null}
                {used ? <IdUsed lost={used.lost} account={accountKey} clientOrderId={ui.clientOrderId} onAnother={props.onAnother} /> : null}
                <DryRunCard ui={ui} block={block} onRetry={props.onDryRun} />
              </>
            }
          />
          <OpenOrdersCard
            orders={orders}
            block={block}
            rows={ui.rows}
            sending={ui.sending}
            quote={quote}
            onAskCancel={props.onAskCancel}
            onMore={props.onMoreOrders}
            onRetry={() => props.onRetry("orders")}
          />
          {asked?.kind === "submit" && ui.dry.answer ? (
            <SubmitDialog
              account={account}
              fields={ui.fields}
              clientOrderId={ui.clientOrderId}
              instrument={props.instrument}
              answer={ui.dry.answer}
              onDismiss={props.onDismiss}
              onConfirm={props.onConfirm}
            />
          ) : null}
          {asked?.kind === "cancel" ? <CancelDialog account={account} order={asked.order} quote={quote} onDismiss={props.onDismiss} onConfirm={props.onConfirm} /> : null}
        </>
      )}
      {account !== null && account.status !== "needs_auth" && head.fetched_at ? (
        <Text size="sm" tone="muted">{`Account read at ${formatClock(head.fetched_at)} UTC`}</Text>
      ) : null}
    </Screen>
  );
}
