import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { errorText } from "../../api/cli";
import {
  checkOrder, keys, type OrderRequest, type OrderResult, type OrderType, type Risk, type Side, submitOrder, useInstruments,
} from "../../api/connectors";
import { type Translate, useI18n } from "../../lib/i18n";
import { markup } from "../RichText";
import { Badge, Modal } from "../ui";
import { orderProblem } from "./orderProblem";

const newId = () => `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

const REASONS = ["unsupported", "missing", "symbol", "inverted", "stale", "inexact"] as const;
type Reason = (typeof REASONS)[number];
const SOURCES = ["limit", "bid", "ask", "reference_price"] as const;
type Source = (typeof SOURCES)[number];

/** The dry run of one exact ticket: `ticket` names what was checked, `request` is the order sent. */
interface Checked { ticket: string; request: OrderRequest; result: OrderResult }

/** Why the service found no trusted price, from its `valuation` check (`no trusted price: <reason>`). */
export function valuationText(t: Translate, detail: string): string {
  const reason = /^no trusted price: ([a-z_]+)/.exec(detail)?.[1];
  return reason && (REASONS as readonly string[]).includes(reason) ? t(`connectors.valuation.${reason as Reason}`) : detail;
}

/** What a failed `caps_currency` check means: the account names no currency, or the symbol is quoted in another. */
export function capsCurrencyText(t: Translate, risk: Risk): string {
  return risk.currency ? t("connectors.capsCurrencyOther", { currency: risk.currency }) : t("connectors.capsCurrencyMissing");
}

const sourceText = (t: Translate, source: string) =>
  (SOURCES as readonly string[]).includes(source) ? t(`connectors.source.${source as Source}`) : source;

/** The service's valuation, shown as it wrote it: the page computes and guesses no value, price or currency. */
function Valuation({ risk }: { risk: Risk }) {
  const { t } = useI18n();
  const none = t("connectors.valueNone");
  const currency = risk.currency ?? null;
  const amount = (value: string | null | undefined) => (value == null ? none : currency ? `${value} ${currency}` : value);
  const checks = risk.checks ?? [];
  const valuation = checks.find((c) => c.name === "valuation" && !c.ok);
  const caps = checks.find((c) => c.name === "caps_currency" && !c.ok);
  return (
    <div className="flex flex-col gap-1">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5" aria-label={t("connectors.valuationLabel")}>
        <dt className="text-muted">{t("connectors.orderValue")}</dt><dd data-testid="order-value">{amount(risk.order_value)}</dd>
        <dt className="text-muted">{t("connectors.price")}</dt><dd data-testid="order-price">{amount(risk.price)}</dd>
        <dt className="text-muted">{t("connectors.priceSource")}</dt><dd data-testid="price-source">{risk.price_source ? sourceText(t, risk.price_source) : none}</dd>
        <dt className="text-muted">{t("connectors.capsCurrency")}</dt><dd data-testid="risk-currency">{currency ?? t("connectors.capsCurrencyNone")}</dd>
        <dt className="text-muted">{t("connectors.capLabel")}</dt><dd data-testid="risk-cap">{amount(risk.cap)}</dd>
        {risk.quote && (
          <>
            <dt className="text-muted">{t("connectors.touch")}</dt>
            <dd data-testid="risk-quote">{t("connectors.touchValue", { bid: risk.quote.bid, ask: risk.quote.ask, at: risk.quote.at })}</dd>
          </>
        )}
      </dl>
      {valuation && <p className="text-bad" data-testid="valuation-reason">{valuationText(t, valuation.detail)}</p>}
      {caps && <p className="text-bad" data-testid="caps-currency-reason">{capsCurrencyText(t, risk)}</p>}
    </div>
  );
}

/** An order ticket: a dry run first, then a separate "Send live" that needs the typed account name.
 *  "Send live" sends exactly the order the shown dry run checked, and only while the ticket is unchanged. */
export function OrderTicket({ accountKey, account, orderTypes }: { accountKey: string; account: string; orderTypes: OrderType[] }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const instruments = useInstruments(accountKey);
  const [symbol, setSymbol] = useState("");
  const [side, setSide] = useState<Side>("BUY");
  const [type, setType] = useState<OrderType>("MARKET");
  const [qty, setQty] = useState("");
  const [price, setPrice] = useState("");
  const [checked, setChecked] = useState<Checked | null>(null);
  const [sent, setSent] = useState<OrderResult | null>(null);
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const [sending, setSending] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const [orderId, setOrderId] = useState(newId);
  // Every edit and every dry run takes a new number; an answer for an older number is dropped.
  const seq = useRef(0);

  const instrument = instruments.data?.find((i) => i.symbol === symbol);
  const local = useMemo(() => (instrument ? checkOrder(instrument, type, qty, type === "LIMIT" ? price : "") : []), [instrument, type, qty, price]);
  const request = (): OrderRequest => ({
    client_order_id: orderId, symbol, side, type, qty,
    ...(type === "LIMIT" ? { limit_price: price } : {}), tif: "DAY",
  });
  const ticket = JSON.stringify([accountKey, request()]);
  const current = checked !== null && checked.ticket === ticket ? checked : null;
  const dry = current?.result ?? null;
  const canSend = !sending && !checking && dry !== null && dry.dry_run && dry.would_submit;

  const changed = <T,>(set: (v: T) => void) => (v: T) => {
    seq.current += 1;
    set(v); setChecked(null); setSent(null); setError(""); setChecking(false);
  };

  const dryRun = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!instrument || local.length || sending) return;
    const mine = ++seq.current;
    const order = request();
    const asked = ticket;
    setChecking(true); setError(""); setSent(null); setChecked(null);
    try {
      const result = await submitOrder(accountKey, order, false);
      if (seq.current === mine) setChecked({ ticket: asked, request: order, result });
    } catch (err) {
      if (seq.current === mine) setError(errorText(err));
    } finally {
      if (seq.current === mine) setChecking(false);
    }
  };

  const sendLive = async () => {
    if (!current || !canSend) return;
    const order = current.request;
    seq.current += 1;
    setSending(true); setError("");
    try {
      setSent(await submitOrder(accountKey, order, true));
      setConfirming(false); setTyped(""); setOrderId(newId());
      void qc.invalidateQueries({ queryKey: keys.orders(accountKey) });
      void qc.invalidateQueries({ queryKey: keys.fills(accountKey) });
      void qc.invalidateQueries({ queryKey: keys.snapshot(accountKey) });
    } catch (err) { setError(errorText(err)); setConfirming(false); setTyped(""); } finally { setChecked(null); setSending(false); }
  };

  const busy = checking || sending;
  return (
    <section className="card flex flex-col gap-3 p-4" aria-label={t("connectors.orderTicket")}>
      <h3 className="font-semibold">{t("connectors.orderTicket")}</h3>
      <form onSubmit={dryRun} className="grid grid-cols-2 gap-3" aria-label={t("connectors.orderForm")}>
        <label className="flex flex-col gap-1">{t("connectors.symbol")}
          <select className="input" value={symbol} disabled={sending} onChange={(e) => changed(setSymbol)(e.target.value)}>
            <option value="">{t("connectors.choose")}</option>
            {instruments.data?.map((i) => <option key={i.symbol} value={i.symbol}>{i.symbol}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">{t("connectors.side")}
          <select className="input" value={side} disabled={sending} onChange={(e) => changed(setSide)(e.target.value as Side)}><option>BUY</option><option>SELL</option></select>
        </label>
        <label className="flex flex-col gap-1">{t("connectors.type")}
          <select className="input" value={type} disabled={sending} onChange={(e) => changed(setType)(e.target.value as OrderType)}>{orderTypes.map((t) => <option key={t}>{t}</option>)}</select>
        </label>
        <label className="flex flex-col gap-1">{t("connectors.quantity")}
          <input className="input" inputMode="decimal" autoComplete="off" value={qty} disabled={sending} onChange={(e) => changed(setQty)(e.target.value)} />
        </label>
        {type === "LIMIT" ? (
          <label className="flex flex-col gap-1">{t("connectors.limitPrice")}
            <input className="input" inputMode="decimal" autoComplete="off" value={price} disabled={sending} onChange={(e) => changed(setPrice)(e.target.value)} />
          </label>
        ) : (
          <p className="self-end text-xs text-muted">{t("connectors.marketPricedByService")}</p>
        )}
        {instrument && (
          <p className="col-span-2 text-xs text-muted">
            {t("connectors.instrumentLimits", { tick: instrument.tick_size, step: instrument.step_size, min: instrument.min_qty, max: instrument.max_qty, notional: instrument.min_notional })}
          </p>
        )}
        <div className="col-span-2" aria-live="polite">
          {qty && local.map((p) => <p key={p.message} className="text-warn">{orderProblem(t, p.message)}</p>)}
        </div>
        <div className="col-span-2 flex gap-2">
          <button className="btn" type="submit" disabled={busy || !instrument || !qty || local.length > 0}>{t("connectors.dryRun")}</button>
          <button className="btn btn-primary" type="button" disabled={!canSend} onClick={() => setConfirming(true)}>{t("connectors.sendLiveMore")}</button>
        </div>
      </form>
      <div aria-live="polite" className="text-bad whitespace-pre-wrap">{error}</div>
      {dry && (
        <div role="status" className="flex flex-col gap-1">
          <p>{t("connectors.dryRunResult")} <Badge kind={dry.would_submit ? "up" : "down"}>would_submit: {String(dry.would_submit)}</Badge></p>
          <Valuation risk={dry.risk} />
          <ul>{(dry.risk.checks ?? []).map((c) => <li key={c.name}><Badge kind={c.ok ? "up" : "down"}>{t(c.ok ? "connectors.ok" : "connectors.fail")}</Badge> {c.name} <span className="text-muted">{c.detail}</span></li>)}</ul>
          {(dry.problems ?? []).map((p) => <p key={p.field + p.message} className="text-warn">{p.field}: {p.message}</p>)}
        </div>
      )}
      {sent?.ack && <p role="status">{t("connectors.sent")} <Badge kind="up">{sent.ack.status}</Badge> {sent.ack.client_order_id}</p>}
      {sent && <Valuation risk={sent.risk} />}
      {confirming && current && (
        <Modal title={t("connectors.sendLiveTitle")} onClose={() => { setConfirming(false); setTyped(""); }} width={480}
          footer={<button className="btn btn-primary" disabled={!canSend || typed !== account} onClick={() => void sendLive()}>{t("connectors.sendLive")}</button>}>
          <p>{markup(t("connectors.sendAbout", { side: current.request.side, qty: current.request.qty, symbol: current.request.symbol, type: current.request.type, key: accountKey, account }))}</p>
          <Valuation risk={current.result.risk} />
          <label className="mt-2 flex flex-col gap-1">{t("connectors.accountName")}
            <input className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </label>
        </Modal>
      )}
    </section>
  );
}
