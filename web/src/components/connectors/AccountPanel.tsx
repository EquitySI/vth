import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../../api/cli";
import {
  type AccountView, accountStatus, CAP_PATTERN, CURRENCY_PATTERN, disableAccount, enableAccount, haltAccount, keys, removeAccount, resumeAccount,
  type Descriptor, STATUS_KIND, useAccountDoctor, useAccountFills, useAccountOrders, useAccountSnapshot,
} from "../../api/connectors";
import { useI18n } from "../../lib/i18n";
import { DataTable } from "../DataTable";
import { markup } from "../RichText";
import { Badge, Loading, Modal, Stat } from "../ui";
import { DoctorList } from "./DoctorList";
import { OrderTicket } from "./OrderTicket";

/** One account: state, controls, snapshot, positions, orders, fills, doctor and the order ticket. */
export function AccountPanel({ account, connector, onAuthenticate, onRemoved }: { account: AccountView; connector: Descriptor; onAuthenticate: () => void; onRemoved: () => void }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const status = accountStatus(account);
  const ready = account.session.present;
  const snapshot = useAccountSnapshot(account.key, ready);
  const orders = useAccountOrders(account.key, ready);
  const fills = useAccountFills(account.key, ready);
  const doctor = useAccountDoctor(account.key);
  const [dialog, setDialog] = useState<"enable" | "halt" | null>(null);
  const [error, setError] = useState("");
  const [typed, setTyped] = useState("");
  const [cap, setCap] = useState("");
  // The user states the caps currency every time: no default, and nothing is read from the account or a symbol.
  const [currency, setCurrency] = useState("");
  const [reason, setReason] = useState("");

  const clear = () => { setTyped(""); setCap(""); setCurrency(""); setReason(""); };
  const open = (which: "enable" | "halt") => { clear(); setError(""); setDialog(which); };
  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); setDialog(null); clear(); await qc.invalidateQueries({ queryKey: keys.all }); } catch (e) { setError(errorText(e)); }
  };
  const canEnable = typed === account.account && CAP_PATTERN.test(cap) && CURRENCY_PATTERN.test(currency);
  const remove = async () => {
    if (!confirm(t("connectors.removeConfirm", { key: account.key }))) return;
    await act(async () => { await removeAccount(account.key); onRemoved(); });
  };
  const isLive = account.environment === "LIVE";
  const snap = snapshot.data;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">{account.key}</h2>
        <Badge kind={isLive ? "warn" : "accent"}>{account.environment.toLowerCase()}</Badge>
        <Badge kind={STATUS_KIND[status]}>{t(`connectors.status.${status}`)}</Badge>
        <span className="text-muted">{t("connectors.cap", { cap: account.max_order_value ?? t("connectors.capNone") })}</span>
        <span className="text-muted" data-testid="caps-currency">{account.caps_currency ? t("connectors.capsIn", { currency: account.caps_currency }) : t("connectors.capsCurrencyUnset")}</span>
        <div className="ml-auto flex gap-2">
          {(!ready || snapshot.isError) && <button className="btn" onClick={onAuthenticate}>{t("connectors.authenticate")}</button>}
          {account.halted ? <button className="btn" onClick={() => void act(() => resumeAccount(account.key))}>{t("connectors.resume")}</button> : <button className="btn" onClick={() => open("halt")}>{t("connectors.halt")}</button>}
          <button className="btn" onClick={() => open("enable")}>{t("connectors.enableLive")}</button>
          {account.live_enabled && <button className="btn" onClick={() => void act(() => disableAccount(account.key))}>{t("connectors.disableLive")}</button>}
          <button className="btn" onClick={() => void remove()}>{t("connectors.remove")}</button>
        </div>
      </div>
      <div aria-live="polite" className="text-bad whitespace-pre-wrap">{error}</div>

      {ready && (snapshot.isLoading ? <Loading /> : snapshot.isError ? <p className="text-bad">{errorText(snapshot.error)}</p> : snap && (
        <>
          <div className="grid grid-cols-3 gap-3">
            <Stat label={t("paper.cash")}>{snap.cash} {snap.currency}</Stat>
            <Stat label={t("paper.equity")}>{snap.equity} {snap.currency}</Stat>
            <Stat label={t("connectors.buyingPower")}>{snap.buying_power} {snap.currency}</Stat>
          </div>
          <h3 className="font-semibold">{t("connectors.positions")}</h3>
          <DataTable columns={[t("connectors.colSymbol"), t("connectors.colQty"), t("connectors.colAvgPrice"), t("connectors.colMarketPrice"), t("connectors.colMarketValue")]} rows={snap.positions.map((p) => [p.symbol, p.qty, p.avg_price, p.market_price, p.market_value])} />
        </>
      ))}
      {!ready && <p className="text-muted">{t("connectors.authToSee")}</p>}

      {ready && (
        <>
          <h3 className="font-semibold">{t("connectors.openOrders")}</h3>
          {orders.isLoading ? <Loading /> : orders.isError ? <p className="text-bad">{errorText(orders.error)}</p> : (
            <DataTable columns={[t("connectors.colClientOrder"), t("connectors.colSymbol"), t("connectors.colSide"), t("connectors.colType"), t("connectors.colQty"), t("connectors.colFilled"), t("connectors.colStatus")]} rows={(orders.data?.open_orders ?? []).map((o) => [o.client_order_id, o.symbol, o.side, o.type, o.qty, o.filled_qty, o.status])} />
          )}
          <h3 className="font-semibold">{t("connectors.recentFills")}</h3>
          {fills.isLoading ? <Loading /> : fills.isError ? <p className="text-bad">{errorText(fills.error)}</p> : (
            <DataTable columns={[t("connectors.colTime"), t("connectors.colSymbol"), t("connectors.colSide"), t("connectors.colQty"), t("connectors.colPrice"), t("connectors.colFee")]} rows={(fills.data?.fills ?? []).slice(-10).map((f) => [f.at, f.symbol, f.side, f.qty, f.price, `${f.fee} ${f.fee_currency}`])} />
          )}
          <OrderTicket key={account.key} accountKey={account.key} account={account.account} orderTypes={connector.capabilities.order_types} />
        </>
      )}

      <h3 className="font-semibold">{t("connectors.doctor")}</h3>
      {doctor.isLoading ? <Loading /> : doctor.isError ? <p className="text-bad">{errorText(doctor.error)}</p> : <DoctorList checks={doctor.data?.checks ?? []} />}

      {dialog === "halt" && (
        <Modal title={t("connectors.haltTitle", { key: account.key })} onClose={() => setDialog(null)} width={460}
          footer={<button className="btn btn-primary" onClick={() => void act(() => haltAccount(account.key, reason))}>{t("connectors.halt")}</button>}>
          <p>{t("connectors.haltAbout")}</p>
          <label className="mt-2 flex flex-col gap-1">{t("connectors.reason")}<input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </Modal>
      )}
      {dialog === "enable" && (
        <Modal title={t("connectors.enableTitle", { key: account.key })} onClose={() => setDialog(null)} width={480}
          footer={<button className="btn btn-primary" disabled={!canEnable} onClick={() => void act(() => enableAccount(account.key, cap, currency, isLive))}>{t("connectors.enable")}</button>}>
          <p>{markup(t("connectors.enableAbout", { account: account.account }))}</p>
          <label className="mt-2 flex flex-col gap-1">{t("connectors.accountName")}<input className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>
          <label className="mt-2 flex flex-col gap-1">{t("connectors.maxOrderValue")}<input className="input" inputMode="decimal" autoComplete="off" value={cap} onChange={(e) => setCap(e.target.value)} /></label>
          <label className="mt-2 flex flex-col gap-1">{t("connectors.capsCurrency")}<input className="input" autoComplete="off" spellCheck={false} maxLength={10} value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} /></label>
          <p className="text-xs text-muted">{t("connectors.capsCurrencyHelp")}</p>
          <div aria-live="polite" className="mt-2 text-bad whitespace-pre-wrap">{error}</div>
        </Modal>
      )}
    </div>
  );
}
