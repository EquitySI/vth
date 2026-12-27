import { screen } from "@testing-library/react-native";
import type { ReactNode } from "react";
import type { AccountHead, AccountFill, AccountSnapshot, DoctorCheck, DriftReport, OpenOrder } from "../../../design/contract/connectors";
import { ApiError, type ScreenState } from "../../../design/contract/common";
import { noop } from "../../../design/primitives/__tests__/harness";
import { AccountDetailView } from "../../account-detail/AccountDetailView";
import { FILLS_PAGE, type AccountBlocks } from "../../account-detail/screen";
import { BesideList, useBeside } from "../../shared/BesideList";
import { Frame, NOW, NOW_ISO, ago, inEveryWay, type Way } from "../../shared/__tests__/states";
import { emptyState, errorState, fullState, loadingState } from "../../shared/state";
import { HaltSheet } from "../../trading-shared/HaltSheet";
import { IDLE_HALT, isHaltOpen, type HaltModel } from "../../trading-shared/haltModel";
import type { BookAccount } from "../../trading-shared/useBook";
import type { HaltControls } from "../../trading-shared/useHalt";
import { TradingLiveView, type TradingLiveViewProps } from "../TradingLiveView";

// What the states of Live and of an account are drawn with: a live account that trades, a halted one, one that needs a
// sign-in, and sandbox money beside real money.

export const failure = new ApiError({ code: "NETWORK", message: "The computer did not answer.", problems: [], retryable: true, command: null }).view;
export const full = <T,>(data: T): ScreenState<T> => fullState(data, NOW_ISO);

const head = (key: string, name: string, over: Partial<AccountHead> = {}): AccountHead =>
  ({
    key,
    connector: key.split(":")[0],
    connector_name: name,
    account: "main",
    environment: "SANDBOX",
    status: "ready",
    halted: false,
    can_halt: true,
    live_enabled: false,
    session: { present: true, expires_at: null },
    authenticated_at: ago(600),
    updated_at: ago(120),
    max_order_value: "50",
    max_notional_per_day: "500",
    max_orders_per_day: 20,
    caps_currency: "USDT",
    strategy: null,
    ...over,
  }) as AccountHead;

export const MAIN = head("binance:main", "Binance Spot", { environment: "LIVE", status: "live", live_enabled: true });
export const HALTED = head("okx:main", "OKX", { environment: "LIVE", status: "halted", halted: true, can_halt: false });
export const NEEDS = head("bybit-sandbox:test", "Bybit", { status: "needs_auth", session: { present: false, expires_at: null }, authenticated_at: null });
export const FAKE = head("fake:main", "Fake connector", { caps_currency: "USD" });

const book = (account: AccountHead, over: Partial<BookAccount> = {}): BookAccount => ({
  ...account,
  currency: "USDT",
  equity: "529.32",
  open_orders: 1,
  positions: 2,
  last_order: { side: "BUY", symbol: "BTCUSDT", at: ago(12) } as BookAccount["last_order"],
  read: "read",
  error: null,
  ...over,
});
const NOTHING = { currency: null, equity: null, open_orders: null, positions: null, last_order: null };
export const ACCOUNTS: BookAccount[] = [book(MAIN), book(HALTED, { equity: "80.00", open_orders: 0 }), book(NEEDS, { ...NOTHING, read: "not_read" }), book(FAKE, { equity: "100000.00", currency: "USD" })];
export const bookOf = book;

export type Check = (way: Way & { t: (en: string, vi: string) => string }) => void | Promise<void>;

export function haltOf(model: Partial<HaltModel> = {}, last: string | null = null): HaltControls {
  const state = { ...IDLE_HALT, ...model };
  return {
    model: state,
    ask: noop,
    cancel: noop,
    confirm: noop,
    halted: new Set(last ? [last] : []),
    last,
    dismiss: noop,
    sheet: (account) => (isHaltOpen(state) ? <HaltSheet model={state} account={account} computer={undefined} onCancel={noop} onConfirm={noop} /> : null),
  };
}

const HINT = { icon: "zap", title: "No account is open", text: "Tap one to see its orders, its positions and its health here." } as const;

/** Live in the app's shell; `detail` is the account over it or beside it. */
export const livePicture = (list: Partial<TradingLiveViewProps> = {}, detail?: ReactNode) => (
  <Frame address="/live">
    <BesideList list={<TradingLiveView state={full(ACCOUNTS)} halt={haltOf()} onRetry={noop} onReread={noop} onOpen={noop} {...list} />} detail={detail} hint={HINT} />
  </Frame>
);

const ways = (element: ReactNode, check: Check, data: unknown) =>
  inEveryWay(element, (way) => check({ ...way, t: (en, vi) => (way.locale === "vi" ? vi : en) }), { data: [ACCOUNTS, data] });

export const liveWays = (over: Partial<TradingLiveViewProps>, check: Check) => ways(livePicture(over), check, over.state?.data);

const later = (minutes: number): string => new Date(NOW.getTime() - minutes * 60_000).toISOString();
export const fill = (id: string, minutes: number, over: Partial<AccountFill> = {}): AccountFill =>
  ({ fill_id: id, client_order_id: `order-${id}`, symbol: "BTCUSDT", side: "BUY", qty: "0.00120", price: "97100.00", fee: "0.00000120", fee_currency: "BTC", at: later(minutes), ...over }) as AccountFill;

export const SNAPSHOT = {
  key: "binance:main",
  currency: "USDT",
  cash: "412.50",
  equity: "529.32",
  buying_power: "412.50",
  positions: [{ symbol: "BTCUSDT", qty: "0.00120", avg_price: "97100.00", market_price: "97350.10", market_value: "116.82" }],
  at: ago(1),
} as unknown as AccountSnapshot;
const ORDERS = [{ client_order_id: "binance-main-1", symbol: "ETHUSDT", side: "SELL", type: "LIMIT", qty: "0.50", filled_qty: "0", limit_price: "3900.00", status: "NEW" }] as unknown as OpenOrder[];
const CHECKS = [{ name: "auth", ok: true, detail: "session valid", fix: "" }, { name: "clock", ok: true, detail: "in sync", fix: "" }] as unknown as DoctorCheck[];
const DRIFT = { alert: "ok", sent: 4, orders: 4, weighted_bps: 3.2, fill_rate: 1, reason: null } as unknown as DriftReport;

export const loaded = (account: AccountHead = MAIN): AccountBlocks => ({
  head: full(account),
  snapshot: full(SNAPSHOT),
  orders: full(ORDERS),
  fills: full([fill("F1", 60), fill("F2", 90)]),
  doctor: full(CHECKS),
  drift: full(DRIFT),
});
export const nothingYet = (): AccountBlocks => ({
  ...loaded(),
  snapshot: full({ ...SNAPSHOT, positions: [] }),
  orders: emptyState([], NOW_ISO),
  fills: emptyState([], NOW_ISO),
  drift: full(null),
});
export const waiting = (slow = false): AccountBlocks => ({
  head: loadingState(slow),
  snapshot: loadingState(slow),
  orders: loadingState(slow),
  fills: loadingState(slow),
  doctor: loadingState(slow),
  drift: loadingState(slow),
});
export const failedAll = (): AccountBlocks => ({ ...waiting(), head: errorState(failure), doctor: errorState(failure) });

function Detail({ account, blocks, halt = haltOf(), fresh = [] }: DetailDraw) {
  const beside = useBeside();
  return (
    <AccountDetailView accountKey={account.key} blocks={blocks} halt={halt} fillRows={FILLS_PAGE} fresh={fresh} onBack={beside ? undefined : noop} onRetry={noop} onMoreFills={noop} />
  );
}

export interface DetailDraw {
  account: AccountHead;
  blocks: AccountBlocks;
  halt?: HaltControls;
  fresh?: AccountFill[];
}

const drawn = (over: Partial<DetailDraw>): DetailDraw => ({ account: MAIN, blocks: loaded(), ...over });

/** An account over Live, or beside it. */
export const accountPicture = (over: Partial<DetailDraw> = {}) => {
  const draw = drawn(over);
  return livePicture({ current: draw.account.key }, <Detail {...draw} />);
};
export const accountWays = (over: Partial<DetailDraw>, check: Check) => {
  const { blocks, fresh } = drawn(over);
  return ways(accountPicture(over), check, [blocks, fresh]);
};

export const button = (name: string | RegExp) => screen.getByRole("button", { name });
export const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
export { loadingState, errorState, emptyState, NOW_ISO };
