import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { errorText } from "../../api/cli";
import { checkOrder, keys, type OrderRequest, type OrderResult, type OrderType, type Side, submitOrder, useInstruments } from "../../api/connectors";
import { useI18n } from "../../lib/i18n";
import { markup } from "../RichText";
import { Badge, Modal } from "../ui";
import { orderProblem } from "./orderProblem";

const newId = () => `web-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

/** An order ticket: a dry run first, then a separate "Send live" that needs the typed account name. */
export function OrderTicket({ accountKey, account, orderTypes }: { accountKey: string; account: string; orderTypes: OrderType[] }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const instruments = useInstruments(accountKey);
  const [symbol, setSymbol] = useState("");
  const [side, setSide] = useState<Side>("BUY");
  const [type, setType] = useState<OrderType>("MARKET");
  const [qty, setQty] = useState("");
  const [price, setPrice] = useState("");
  const [ref, setRef] = useState("");
  const [dry, setDry] = useState<OrderResult | null>(null);
  const [sent, setSent] = useState<OrderResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const [orderId, setOrderId] = useState(newId);

  const instrument = instruments.data?.find((i) => i.symbol === symbol);
  const local = useMemo(
    () => (instrument ? checkOrder(instrument, type, qty, type === "LIMIT" ? price : ref) : []),
    [instrument, type, qty, price, ref],
  );
  const request = (): OrderRequest => ({
    client_order_id: orderId, symbol, side, type, qty,
    ...(type === "LIMIT" ? { limit_price: price } : {}), tif: "DAY",
  });
  const reference = type === "MARKET" ? ref : "";

  const changed = <T,>(set: (v: T) => void) => (v: T) => { set(v); setDry(null); setSent(null); setError(""); };

  const dryRun = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!instrument || local.length) return;
    setBusy(true); setError(""); setSent(null);
    try { setDry(await submitOrder(accountKey, request(), false, reference)); } catch (err) { setDry(null); setError(errorText(err)); } finally { setBusy(false); }
  };

  const sendLive = async () => {
    setBusy(true); setError("");
    try {
      setSent(await submitOrder(accountKey, request(), true, reference));
      setConfirming(false); setTyped(""); setOrderId(newId());
      void qc.invalidateQueries({ queryKey: keys.orders(accountKey) });
      void qc.invalidateQueries({ queryKey: keys.fills(accountKey) });
      void qc.invalidateQueries({ queryKey: keys.snapshot(accountKey) });
    } catch (err) { setError(errorText(err)); setConfirming(false); setTyped(""); } finally { setDry(null); setBusy(false); }
  };

  return (
    <section className="card flex flex-col gap-3 p-4" aria-label={t("connectors.orderTicket")}>
      <h3 className="font-semibold">{t("connectors.orderTicket")}</h3>
      <form onSubmit={dryRun} className="grid grid-cols-2 gap-3" aria-label={t("connectors.orderForm")}>
        <label className="flex flex-col gap-1">{t("connectors.symbol")}
          <select className="input" value={symbol} onChange={(e) => changed(setSymbol)(e.target.value)}>
            <option value="">{t("connectors.choose")}</option>
            {instruments.data?.map((i) => <option key={i.symbol} value={i.symbol}>{i.symbol}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">{t("connectors.side")}
          <select className="input" value={side} onChange={(e) => changed(setSide)(e.target.value as Side)}><option>BUY</option><option>SELL</option></select>
        </label>
        <label className="flex flex-col gap-1">{t("connectors.type")}
          <select className="input" value={type} onChange={(e) => changed(setType)(e.target.value as OrderType)}>{orderTypes.map((t) => <option key={t}>{t}</option>)}</select>
        </label>
        <label className="flex flex-col gap-1">{t("connectors.quantity")}
          <input className="input" inputMode="decimal" autoComplete="off" value={qty} onChange={(e) => changed(setQty)(e.target.value)} />
        </label>
        {type === "LIMIT" ? (
          <label className="flex flex-col gap-1">{t("connectors.limitPrice")}
            <input className="input" inputMode="decimal" autoComplete="off" value={price} onChange={(e) => changed(setPrice)(e.target.value)} />
          </label>
        ) : (
          <label className="flex flex-col gap-1">{t("connectors.referencePrice")}
            <input className="input" inputMode="decimal" autoComplete="off" value={ref} onChange={(e) => changed(setRef)(e.target.value)} />
          </label>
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
          <button className="btn btn-primary" type="button" disabled={busy || !dry?.would_submit} onClick={() => setConfirming(true)}>{t("connectors.sendLiveMore")}</button>
        </div>
      </form>
      <div aria-live="polite" className="text-bad whitespace-pre-wrap">{error}</div>
      {dry && (
        <div role="status" className="flex flex-col gap-1">
          <p>{t("connectors.dryRunResult")} <Badge kind={dry.would_submit ? "up" : "down"}>would_submit: {String(dry.would_submit)}</Badge></p>
          <ul>{dry.risk.checks.map((c) => <li key={c.name}><Badge kind={c.ok ? "up" : "down"}>{t(c.ok ? "connectors.ok" : "connectors.fail")}</Badge> {c.name} <span className="text-muted">{c.detail}</span></li>)}</ul>
          {dry.problems.map((p) => <p key={p.field + p.message} className="text-warn">{p.field}: {p.message}</p>)}
        </div>
      )}
      {sent?.ack && <p role="status">{t("connectors.sent")} <Badge kind="up">{sent.ack.status}</Badge> {sent.ack.client_order_id}</p>}
      {confirming && (
        <Modal title={t("connectors.sendLiveTitle")} onClose={() => { setConfirming(false); setTyped(""); }} width={480}
          footer={<button className="btn btn-primary" disabled={busy || typed !== account} onClick={() => void sendLive()}>{t("connectors.sendLive")}</button>}>
          <p>{markup(t("connectors.sendAbout", { side, qty, symbol, type, key: accountKey, account }))}</p>
          <label className="mt-2 flex flex-col gap-1">{t("connectors.accountName")}
            <input className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </label>
        </Modal>
      )}
    </section>
  );
}
