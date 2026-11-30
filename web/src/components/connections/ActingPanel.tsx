import { useQueryClient } from "@tanstack/react-query";
import { Check, Clipboard } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { errorText } from "../../api/cli";
import {
  actQueries, cancelCommand, confirmCommand, denyProposal, GRANT_HELP, type Grant, openOrdersCommand, type Proposal, PROPOSALS_LIMIT,
  revokeAll, revokeGrant, type RevokeResult, UNKNOWN_COMMAND, useGrants, useProposal, useProposals,
} from "../../api/exportAct";
import { useExportKeys } from "../../api/exportKeys";
import { useI18n } from "../../lib/i18n";
import { Badge, Empty, Loading, Modal } from "../ui";

/** Act grants and proposals (Spec 38 section 7.4). The page denies and revokes; a person confirms each
 *  proposal in a terminal, so the page only copies that command. Every value from the server is shown
 *  as text. */
export function ActingPanel() {
  const { t } = useI18n();
  const qc = useQueryClient();
  const keys = useExportKeys();
  const names = new Map((keys.data ?? []).map((k) => [k.id, k.name]));
  const keyName = (id: string) => names.get(id) ?? id;
  const [stopping, setStopping] = useState(false);
  const [reports, setReports] = useState<{ n: number; report: Report }[]>([]);
  const seq = useRef(0);
  const add = (report: Report) => {
    seq.current += 1;
    const n = seq.current;
    setReports((now) => [{ n, report }, ...now]);
    void refresh();
  };

  const refresh = async () => {
    await Promise.allSettled([
      qc.invalidateQueries({ queryKey: actQueries.grants }),
      qc.invalidateQueries({ queryKey: actQueries.proposals }),
    ]);
  };

  return (
    <section aria-label={t("acting.title")} className="card flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">{t("acting.title")}</h2>
        <button type="button" className="btn border-bad text-bad" onClick={() => setStopping(true)}>{t("acting.stopAll")}</button>
      </div>
      <p className="text-warn">{t("acting.notice")}</p>
      <div className="flex flex-col gap-1">
        <span className="text-muted">{t("acting.grantHelp")}</span>
        <pre className="code overflow-auto whitespace-pre-wrap break-all rounded-lg border border-line bg-panel2 p-2">{GRANT_HELP}</pre>
      </div>
      {stopping && <StopAllDialog onClose={() => setStopping(false)} onDone={add} />}
      {reports.map(({ n, report }) => <ReportBox key={n} report={report} onDismiss={() => setReports((now) => now.filter((r) => r.n !== n))} />)}
      <Grants keyName={keyName} onReport={add} />
      <Proposals keyName={keyName} refresh={refresh} />
    </section>
  );
}

/** What the last revoke or stop did, kept until the user dismisses it, so a refresh never hides it. */
type Report = { kind: "all" | "one"; grant?: string; result: RevokeResult } | { kind: "all" | "one"; grant?: string; error: string };

function CopyButton({ text, label, shown }: { text: string; label: string; shown?: string }) {
  const { t } = useI18n();
  const [state, setState] = useState<"" | "copied" | "failed">("");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
      setTimeout(() => setState(""), 1500);
    } catch {
      setState("failed");
    }
  };
  return (
    <button type="button" className="btn btn-sm shrink-0" aria-label={label} onClick={() => void copy()}>
      {state === "copied" ? <Check size={12} /> : <Clipboard size={12} />}
      {state === "copied" ? t("common.copied") : state === "failed" ? t("acting.copyFailed") : (shown ?? t("common.copy"))}
    </button>
  );
}

function Command({ text, label }: { text: string | null; label: string }) {
  const { t } = useI18n();
  if (text === null) return <span className="text-bad">{t("acting.noCommand")}</span>;
  return (
    <span className="flex flex-wrap items-center gap-2">
      <code className="code break-all">{text}</code>
      <CopyButton text={text} label={label} />
    </span>
  );
}

/** One send per click: a second click while the first is running is ignored, even before React
 *  re-renders the disabled button. */
function useOnce() {
  const running = useRef(new Set<string>());
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const once = async (id: string, work: () => Promise<void>) => {
    if (running.current.has(id)) return;
    running.current.add(id);
    setBusy(new Set(running.current));
    try {
      await work();
    } finally {
      running.current.delete(id);
      setBusy(new Set(running.current));
    }
  };
  return { busy, once };
}

function StopAllDialog({ onClose, onDone }: { onClose: () => void; onDone: (r: Report) => void }) {
  const { t } = useI18n();
  const { busy, once } = useOnce();
  const stop = () =>
    once("all", async () => {
      let report: Report;
      try {
        report = { kind: "all", result: await revokeAll() };
      } catch (err) {
        report = { kind: "all", error: errorText(err) };
      }
      onDone(report);
      onClose();
    });
  return (
    <Modal
      title={t("acting.stopAllTitle")}
      onClose={() => !busy.size && onClose()}
      width={520}
      footer={
        <>
          <button type="button" className="btn" disabled={busy.size > 0} onClick={onClose}>{t("acting.cancel")}</button>
          <button type="button" className="btn border-bad text-bad" disabled={busy.size > 0} onClick={() => void stop()}>
            {busy.size ? t("acting.stopping") : t("acting.stopAllConfirm")}
          </button>
        </>
      }
    >
      <p>{t("acting.stopAllText")}</p>
    </Modal>
  );
}

function ReportBox({ report, onDismiss }: { report: Report; onDismiss: () => void }) {
  const { t } = useI18n();
  const title = report.kind === "all" ? t("acting.stopResult") : t("acting.revokeResult", { id: report.grant ?? "" });
  return (
    <section aria-label={title} role="status" className="flex flex-col gap-2 rounded-lg border border-line2 p-3">
      <div className="flex items-center justify-between gap-2">
        <strong>{title}</strong>
        <button type="button" className="btn btn-sm" onClick={onDismiss}>{t("acting.dismiss")}</button>
      </div>
      {"error" in report ? (
        <p className="text-bad whitespace-pre-wrap">{t("acting.revokeFailed", { error: report.error })}</p>
      ) : (
        <RevokeLists report={report} result={report.result} />
      )}
    </section>
  );
}

function RevokeLists({ report, result }: { report: Report; result: RevokeResult }) {
  const { t } = useI18n();
  const missed = report.kind === "one" && !result.revoked.includes(report.grant ?? "");
  const accounts = [...new Set([...result.in_flight, ...result.maybe_open].map((p) => p.account))].sort();
  return (
    <>
      {missed ? (
        <p className="text-bad">{t("acting.notRevoked")}</p>
      ) : (
        <p className={result.revoked.length ? "text-good" : "text-warn"}>
          {t("acting.revokedCount", { n: result.revoked.length, v: result.voided.length })}
        </p>
      )}
      {result.voided.length > 0 && <p>{t("acting.voided")} <span className="code">{result.voided.join(", ")}</span></p>}
      {result.in_flight.length > 0 && (
        <div className="flex flex-col gap-1">
          <strong className="text-warn">{t("acting.inFlight")}</strong>
          <ul aria-label={t("acting.inFlight")} className="list-disc pl-5">
            {result.in_flight.map((p) => <li key={p.id}><span className="code">{p.id}</span> {p.account} {what(p)}</li>)}
          </ul>
        </div>
      )}
      {result.maybe_open.length > 0 && (
        <div className="flex flex-col gap-1">
          <strong className="text-warn">{t("acting.maybeOpen")}</strong>
          <ul aria-label={t("acting.maybeOpen")} className="flex flex-col gap-1">
            {result.maybe_open.map((p) => (
              <li key={p.id} className="flex flex-col gap-1">
                <span><span className="code">{p.id}</span> {p.account} {what(p)}</span>
                <Command text={cancelCommand(p.account, p.client_order_id)} label={t("acting.copyCancel", { id: p.id })} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {accounts.length > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-muted">{t("acting.checkOpen")}</span>
          {accounts.map((a) => <Command key={a} text={openOrdersCommand(a)} label={t("acting.copyOpen", { account: a })} />)}
        </div>
      )}
      <div className="flex flex-col gap-1">
        <span className="text-muted">{t("acting.unknownNote")}</span>
        <Command text={UNKNOWN_COMMAND} label={t("acting.copyUnknown")} />
      </div>
    </>
  );
}

const what = (p: Proposal): string =>
  p.action === "cancel"
    ? `CANCEL ${p.target ?? ""}`
    : `${p.side ?? ""} ${p.type ?? ""} ${p.qty ?? ""} ${p.symbol ?? ""} @ ${p.limit_price ?? ""} ${p.tif ?? ""}`;

/** A refresh that failed leaves the last rows on screen: they are dimmed and dated, never shown as now. */
function Freshness({ error, updatedAt, children }: { error: unknown; updatedAt: number; children: ReactNode }) {
  const { t } = useI18n();
  const stale = error != null;
  const at = updatedAt ? new Date(updatedAt).toISOString().replace(/\.\d{3}Z$/, "Z") : "";
  return (
    <div className="flex flex-col gap-1" data-stale={stale ? "true" : undefined}>
      {stale && <p role="alert" className="text-bad whitespace-pre-wrap">{t("acting.stale", { at, error: errorText(error) })}</p>}
      <div className={stale ? "opacity-50" : ""}>{children}</div>
    </div>
  );
}

const GRANT_STATE = { active: "up", expired: "warn", revoked: "down", "key inactive": "down" } as const;

function Grants({ keyName, onReport }: { keyName: (id: string) => string; onReport: (r: Report) => void }) {
  const { t } = useI18n();
  const grants = useGrants();
  const [asking, setAsking] = useState<Grant | null>(null);
  const { busy, once } = useOnce();
  const rows = grants.data ?? [];

  const revoke = (g: Grant) =>
    once(g.id, async () => {
      let report: Report;
      try {
        report = { kind: "one", grant: g.id, result: await revokeGrant(g.id) };
      } catch (err) {
        report = { kind: "one", grant: g.id, error: errorText(err) };
      }
      setAsking(null);
      onReport(report);
    });

  const cols = ["key", "account", "mode", "symbols", "maxOrder", "maxOrders", "maxNotional", "today", "expires", "state"] as const;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold">{t("acting.grants")}</h3>
      {grants.isPending ? <Loading /> : grants.isError && !grants.data ? <p role="alert" className="text-bad">{errorText(grants.error)}</p> : (
        <Freshness error={grants.isError ? grants.error : null} updatedAt={grants.dataUpdatedAt}>
          {rows.length === 0 ? <Empty>{t("acting.noGrants")}</Empty> : (
            <div className="overflow-auto">
              <table className="grid" aria-label={t("acting.grants")}>
                <thead><tr>{cols.map((c) => <th key={c}>{t(`acting.grant.${c}`)}</th>)}<th /></tr></thead>
                <tbody>
                  {rows.map((g) => (
                    <tr key={g.id} data-grant={g.id}>
                      <td>{keyName(g.key_id)}</td>
                      <td className="code">{g.account}</td>
                      <td><Badge kind={g.mode === "send" ? "warn" : ""}>{g.mode === "send" ? "SEND" : "DRY RUN"}</Badge></td>
                      <td>
                        <ul aria-label={t("acting.symbolsOf", { id: g.id })}>
                          {Object.entries(g.symbols).map(([name, s]) => <li key={name} className="whitespace-nowrap">{t("acting.symbolMax", { symbol: name, qty: s.max_qty })}</li>)}
                        </ul>
                      </td>
                      <td className="num text-right whitespace-nowrap">{g.max_order_value} {g.quote}</td>
                      <td className="num text-right">{g.max_orders_per_day}</td>
                      <td className="num text-right whitespace-nowrap">{g.max_notional_per_day} {g.quote}</td>
                      <td>
                        {t("acting.usage", { orders: g.usage.orders, maxOrders: g.max_orders_per_day, notional: g.usage.notional, quote: g.quote, pending: g.usage.pending, maxPending: g.max_pending })}
                      </td>
                      <td>{g.expires_at}</td>
                      <td><Badge kind={GRANT_STATE[g.state] ?? ""}>{g.state}</Badge></td>
                      <td>
                        {g.revoked_at === null && (
                          <button type="button" className="btn btn-sm" disabled={busy.has(g.id)} aria-label={t("acting.revokeOne", { id: g.id })} onClick={() => setAsking(g)}>
                            {t("acting.revoke")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Freshness>
      )}
      {asking && (
        <Modal
          title={t("acting.revokeTitle", { id: asking.id })}
          onClose={() => !busy.size && setAsking(null)}
          width={520}
          footer={
            <>
              <button type="button" className="btn" disabled={busy.size > 0} onClick={() => setAsking(null)}>{t("acting.cancel")}</button>
              <button type="button" className="btn border-bad text-bad" disabled={busy.size > 0} onClick={() => void revoke(asking)}>
                {busy.size ? t("acting.revoking") : t("acting.revokeConfirm")}
              </button>
            </>
          }
        >
          <p>{t("acting.revokeText", { key: keyName(asking.key_id), account: asking.account })}</p>
        </Modal>
      )}
    </div>
  );
}

const PROPOSAL_STATE: Partial<Record<Proposal["state"], "up" | "down" | "warn" | "accent">> = {
  PENDING: "accent", CONFIRMED: "warn", SENT: "up", CHECKED: "up", FAILED: "down", UNKNOWN: "warn", DENIED: "down", VOIDED: "down",
};

const outcomeText = (p: Proposal): string => {
  const o = p.outcome;
  if (!o) return "";
  return [o.code, o.status, o.duplicate ? "duplicate" : "", o.venue_order_id ?? ""].filter(Boolean).join(" ");
};

function timeLeft(expires: string, now: number): string {
  const ms = Date.parse(expires) - now;
  if (!Number.isFinite(ms) || ms <= 0) return "0s";
  const s = Math.floor(ms / 1000);
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

function Proposals({ keyName, refresh }: { keyName: (id: string) => string; refresh: () => Promise<void> }) {
  const { t } = useI18n();
  const proposals = useProposals();
  const { busy, once } = useOnce();
  const [open, setOpen] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, { ok: boolean; text: string }>>({});
  const rows = proposals.data ?? [];
  const now = Date.now();

  const deny = (id: string) =>
    once(id, async () => {
      try {
        const done = await denyProposal(id);
        const ok = done.proposal.id === id && done.proposal.state === "DENIED";
        setNotes((n) => ({ ...n, [id]: ok ? { ok, text: t("acting.denied") } : { ok, text: t("acting.denyUnclear", { state: done.proposal.state }) } }));
      } catch (err) {
        setNotes((n) => ({ ...n, [id]: { ok: false, text: t("acting.denyFailed", { error: errorText(err) }) } }));
      }
      await refresh();
    });

  const cols = ["id", "key", "account", "action", "value", "state", "created", "left", "outcome"] as const;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold">{t("acting.proposals")}</h3>
      {proposals.isPending ? <Loading /> : proposals.isError && !proposals.data ? <p role="alert" className="text-bad">{errorText(proposals.error)}</p> : (
        <Freshness error={proposals.isError ? proposals.error : null} updatedAt={proposals.dataUpdatedAt}>
          {rows.length >= PROPOSALS_LIMIT && <p className="text-warn">{t("acting.capped", { n: PROPOSALS_LIMIT })}</p>}
          {rows.length === 0 ? <Empty>{t("acting.noProposals")}</Empty> : (
            <div className="overflow-auto">
              <table className="grid" aria-label={t("acting.proposals")}>
                <thead><tr>{cols.map((c) => <th key={c}>{t(`acting.proposal.${c}`)}</th>)}<th /></tr></thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id} data-proposal={p.id} className={open === p.id ? "bg-accent-bg" : ""}>
                      <td>
                        <button type="button" className="code underline-offset-2 hover:underline" aria-label={t("acting.openCalls", { id: p.id })} onClick={() => setOpen(open === p.id ? null : p.id)}>{p.id}</button>
                      </td>
                      <td>{keyName(p.key_id)}</td>
                      <td className="code">{p.account}</td>
                      <td className="code whitespace-nowrap">{what(p)}</td>
                      <td className="num text-right whitespace-nowrap">{p.order_value === null ? "" : `${p.order_value} ${p.quote}`}</td>
                      <td><Badge kind={PROPOSAL_STATE[p.state] ?? ""}>{p.state}</Badge></td>
                      <td className="whitespace-nowrap">{p.created_at}</td>
                      <td className="whitespace-nowrap">{p.state === "PENDING" ? timeLeft(p.expires_at, now) : ""}</td>
                      <td className="code">{outcomeText(p)}</td>
                      <td>
                        <div className="flex flex-col gap-1">
                          {p.state === "PENDING" && (
                            <div className="flex flex-wrap gap-1">
                              <button type="button" className="btn btn-sm" disabled={busy.has(p.id)} aria-label={t("acting.denyOne", { id: p.id })} onClick={() => void deny(p.id)}>
                                {busy.has(p.id) ? t("acting.denying") : t("acting.deny")}
                              </button>
                              <ConfirmCopy id={p.id} />
                            </div>
                          )}
                          <Note note={notes[p.id]} />
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Freshness>
      )}
      {open && <Calls id={open} />}
    </div>
  );
}

function Note({ note }: { note: { ok: boolean; text: string } | undefined }) {
  if (!note) return null;
  return <span role="status" className={note.ok ? "text-good" : "text-bad whitespace-pre-wrap"}>{note.text}</span>;
}

function ConfirmCopy({ id }: { id: string }) {
  const { t } = useI18n();
  const text = confirmCommand(id);
  if (text === null) return <span className="text-bad">{t("acting.noCommand")}</span>;
  return <CopyButton text={text} label={t("acting.copyConfirm", { id })} shown={t("acting.copyConfirmShort")} />;
}

function Calls({ id }: { id: string }) {
  const { t } = useI18n();
  const detail = useProposal(id);
  const cols = ["seq", "at", "tool", "result", "peer"] as const;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold">{t("acting.callsOf", { id })}</h3>
      {detail.isPending ? <Loading /> : detail.isError && !detail.data ? <p role="alert" className="text-bad">{errorText(detail.error)}</p> : (
        <Freshness error={detail.isError ? detail.error : null} updatedAt={detail.dataUpdatedAt}>
          {(detail.data?.calls ?? []).length === 0 ? <Empty>{t("acting.noCalls")}</Empty> : (
            <table className="grid" aria-label={t("acting.callsOf", { id })}>
              <thead><tr>{cols.map((c) => <th key={c}>{t(`acting.call.${c}`)}</th>)}</tr></thead>
              <tbody>
                {(detail.data?.calls ?? []).map((c) => (
                  <tr key={c.seq}><td className="num">{c.seq}</td><td>{c.at}</td><td>{c.tool}</td><td>{c.result}</td><td>{c.peer}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </Freshness>
      )}
    </div>
  );
}
