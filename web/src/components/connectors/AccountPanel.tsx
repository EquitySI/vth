import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { errorText } from "../../api/cli";
import {
  type AccountView, accountStatus, disableAccount, enableAccount, haltAccount, keys, removeAccount, resumeAccount,
  type Descriptor, STATUS_KIND, useAccountDoctor, useAccountFills, useAccountOrders, useAccountSnapshot,
} from "../../api/connectors";
import { DataTable } from "../DataTable";
import { Badge, Loading, Modal, Stat } from "../ui";
import { DoctorList } from "./DoctorList";
import { OrderTicket } from "./OrderTicket";

/** One account: state, controls, snapshot, positions, orders, fills, doctor and the order ticket. */
export function AccountPanel({ account, connector, onAuthenticate, onRemoved }: { account: AccountView; connector: Descriptor; onAuthenticate: () => void; onRemoved: () => void }) {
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
  const [reason, setReason] = useState("");

  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); setDialog(null); setTyped(""); setCap(""); setReason(""); await qc.invalidateQueries({ queryKey: keys.all }); } catch (e) { setError(errorText(e)); }
  };
  const remove = async () => {
    if (!confirm(`Remove the credentials of ${account.key}? Its order audit and halt file stay.`)) return;
    await act(async () => { await removeAccount(account.key); onRemoved(); });
  };
  const isLive = account.environment === "LIVE";
  const snap = snapshot.data;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">{account.key}</h2>
        <Badge kind={isLive ? "warn" : "accent"}>{account.environment.toLowerCase()}</Badge>
        <Badge kind={STATUS_KIND[status]}>{status}</Badge>
        <span className="text-muted">cap {account.max_order_value ?? "none"}</span>
        <div className="ml-auto flex gap-2">
          {(!ready || snapshot.isError) && <button className="btn" onClick={onAuthenticate}>Authenticate</button>}
          {account.halted ? <button className="btn" onClick={() => void act(() => resumeAccount(account.key))}>Resume</button> : <button className="btn" onClick={() => setDialog("halt")}>Halt</button>}
          <button className="btn" onClick={() => setDialog("enable")}>Enable live…</button>
          {account.live_enabled && <button className="btn" onClick={() => void act(() => disableAccount(account.key))}>Disable live</button>}
          <button className="btn" onClick={() => void remove()}>Remove</button>
        </div>
      </div>
      <div aria-live="polite" className="text-bad whitespace-pre-wrap">{error}</div>

      {ready && (snapshot.isLoading ? <Loading /> : snapshot.isError ? <p className="text-bad">{errorText(snapshot.error)}</p> : snap && (
        <>
          <div className="grid grid-cols-3 gap-3">
            <Stat label="Cash">{snap.cash} {snap.currency}</Stat>
            <Stat label="Equity">{snap.equity} {snap.currency}</Stat>
            <Stat label="Buying power">{snap.buying_power} {snap.currency}</Stat>
          </div>
          <h3 className="font-semibold">Positions</h3>
          <DataTable columns={["symbol", "qty", "avg price", "market price", "market value"]} rows={snap.positions.map((p) => [p.symbol, p.qty, p.avg_price, p.market_price, p.market_value])} />
        </>
      ))}
      {!ready && <p className="text-muted">Authenticate this account to see its balances and send orders.</p>}

      {ready && (
        <>
          <h3 className="font-semibold">Open orders</h3>
          {orders.isLoading ? <Loading /> : orders.isError ? <p className="text-bad">{errorText(orders.error)}</p> : (
            <DataTable columns={["client order", "symbol", "side", "type", "qty", "filled", "status"]} rows={(orders.data?.open_orders ?? []).map((o) => [o.client_order_id, o.symbol, o.side, o.type, o.qty, o.filled_qty, o.status])} />
          )}
          <h3 className="font-semibold">Recent fills</h3>
          {fills.isLoading ? <Loading /> : fills.isError ? <p className="text-bad">{errorText(fills.error)}</p> : (
            <DataTable columns={["time", "symbol", "side", "qty", "price", "fee"]} rows={(fills.data?.fills ?? []).slice(-10).map((f) => [f.at, f.symbol, f.side, f.qty, f.price, `${f.fee} ${f.fee_currency}`])} />
          )}
          <OrderTicket accountKey={account.key} account={account.account} orderTypes={connector.capabilities.order_types} />
        </>
      )}

      <h3 className="font-semibold">Doctor</h3>
      {doctor.isLoading ? <Loading /> : doctor.isError ? <p className="text-bad">{errorText(doctor.error)}</p> : <DoctorList checks={doctor.data?.checks ?? []} />}

      {dialog === "halt" && (
        <Modal title={`Halt ${account.key}`} onClose={() => setDialog(null)} width={460}
          footer={<button className="btn btn-primary" onClick={() => void act(() => haltAccount(account.key, reason))}>Halt</button>}>
          <p>Every submit is refused until you resume.</p>
          <label className="mt-2 flex flex-col gap-1">Reason<input className="input" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        </Modal>
      )}
      {dialog === "enable" && (
        <Modal title={`Enable live sending for ${account.key}`} onClose={() => setDialog(null)} width={480}
          footer={<button className="btn btn-primary" disabled={typed !== account.account || !/^\d+(\.\d+)?$/.test(cap)} onClick={() => void act(() => enableAccount(account.key, cap, isLive))}>Enable</button>}>
          <p>Orders over the cap are refused. Type the account name <code>{account.account}</code> and the largest order value to confirm.</p>
          <label className="mt-2 flex flex-col gap-1">Account name<input className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} /></label>
          <label className="mt-2 flex flex-col gap-1">Max order value<input className="input" inputMode="decimal" autoComplete="off" value={cap} onChange={(e) => setCap(e.target.value)} /></label>
          <div aria-live="polite" className="mt-2 text-bad whitespace-pre-wrap">{error}</div>
        </Modal>
      )}
    </div>
  );
}
