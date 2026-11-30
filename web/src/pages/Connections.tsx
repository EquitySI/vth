import { useQueryClient } from "@tanstack/react-query";
import { Check, Clipboard } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { errorText } from "../api/cli";
import { isDesktop } from "../api/desktop";
import {
  connectionBase, createKey, type ExportKeyRow, EVENTS_PATH, keyQueries, maskedKey, MCP_PATH, type NewKey,
  parseOrigins, revokeAll, revokeKey, type RevokeResult, type Topic, TOPICS, useExportKey, useExportKeys,
} from "../api/exportKeys";
import { ActingPanel } from "../components/connections/ActingPanel";
import { DataTable } from "../components/DataTable";
import { Page } from "../components/Layout";
import { Badge, Empty, Loading } from "../components/ui";
import { rich, useI18n } from "../lib/i18n";

/** Connections: export keys and the addresses other apps use to read live changes (Spec 38 section 8.1).
 *  A new key lives only in the state of the one-time panel and is gone when the panel closes. */
export function Connections() {
  const { t } = useI18n();
  const base = connectionBase();
  const [created, setCreated] = useState<NewKey | null>(null);
  return (
    <Page title={t("connections.title")} sub={t("connections.sub")}>
      <Addresses base={base} />
      <section aria-label={t("connections.newKey")} className="card flex flex-col gap-3 p-4">
        <h2 className="font-semibold">{t("connections.newKey")}</h2>
        {created && <OneTimePanel key={created.id} created={created} onClose={() => setCreated(null)} />}
        <NewKeyForm base={base} onCreated={setCreated} />
      </section>
      <Keys />
      <ActingPanel />
    </Page>
  );
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <button type="button" className="btn btn-sm shrink-0" aria-label={label} onClick={() => void copy()}>
      {copied ? <Check size={12} /> : <Clipboard size={12} />} {copied ? t("common.copied") : t("common.copy")}
    </button>
  );
}

function Line({ label, shown, copy, copyLabel, note }: { label: string; shown: string; copy: string; copyLabel: string; note?: string }) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center justify-between gap-2">
        <span className="text-muted">{label}{note && <span className="ml-2 text-warn">{note}</span>}</span>
        <CopyButton text={copy} label={copyLabel} />
      </div>
      <pre className="code overflow-auto whitespace-pre-wrap break-all rounded-lg border border-line bg-panel2 p-2">{shown}</pre>
    </div>
  );
}

function Addresses({ base }: { base: string }) {
  const { t } = useI18n();
  const events = `${base}${EVENTS_PATH}`;
  const mcp = `${base}${MCP_PATH}`;
  return (
    <section aria-label={t("connections.addresses")} className="card flex flex-col gap-3 p-4">
      <h2 className="font-semibold">{t("connections.addresses")}</h2>
      {isDesktop() && <p className="text-warn">{rich(t("connections.desktopNote", { base }))}</p>}
      <Line label={t("connections.sseUrl")} shown={events} copy={events} copyLabel={t("connections.copy", { what: t("connections.sseUrl") })} />
      <Line label={t("connections.mcpUrl")} shown={mcp} copy={mcp} copyLabel={t("connections.copy", { what: t("connections.mcpUrl") })} />
      <p className="text-muted">{rich(t("connections.addressesHint"))}</p>
    </section>
  );
}

/** The new key, once: masked until Reveal, in the snippets too. Closing it drops the key. It is keyed by
 *  the key id, so a second create starts a fresh, masked panel. */
function OneTimePanel({ created, onClose }: { created: NewKey; onClose: () => void }) {
  const { t } = useI18n();
  const [revealed, setRevealed] = useState(false);
  const show = (text: string) => (revealed ? text : text.split(created.key).join(maskedKey(created.hint)));
  const copyLabel = (what: string) => t("connections.copy", { what });
  return (
    <section aria-label={t("connections.panel")} className="flex flex-col gap-3 rounded-lg border border-accent p-3">
      <div className="flex flex-wrap items-center gap-2">
        <strong>{t("connections.panelTitle", { name: created.name })}</strong>
        <code className="code">{show(created.key)}</code>
        <button type="button" className="btn btn-sm" onClick={() => setRevealed(!revealed)}>{revealed ? t("connections.hide") : t("connections.reveal")}</button>
        <button type="button" className="btn btn-sm btn-primary ml-auto" onClick={onClose}>{t("connections.close")}</button>
      </div>
      <p className="text-warn">{t("connections.shownOnce")}</p>
      {created.eventsWithKey && (
        <Line label={t("connections.eventsWithKey")} note={t("connections.eventsWithKeyNote")} shown={show(created.eventsWithKey)} copy={created.eventsWithKey} copyLabel={copyLabel(t("connections.eventsWithKey"))} />
      )}
      <Line label={t("connections.sseUrl")} shown={created.events} copy={created.events} copyLabel={copyLabel(t("connections.sseUrl"))} />
      <Line label={t("connections.header")} shown={show(created.header)} copy={created.header} copyLabel={copyLabel(t("connections.header"))} />
      <Line label={t("connections.curl")} shown={show(created.curl)} copy={created.curl} copyLabel={copyLabel(t("connections.curl"))} />
      <Line label={t("connections.mcpConfig")} shown={show(created.mcpConfig)} copy={created.mcpConfig} copyLabel={copyLabel(t("connections.mcpConfig"))} />
    </section>
  );
}

function NewKeyForm({ base, onCreated }: { base: string; onCreated: (key: NewKey) => void }) {
  const { t } = useI18n();
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [topics, setTopics] = useState<Topic[]>([...TOPICS]);
  const [origins, setOrigins] = useState("");
  const [days, setDays] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // A create that answers after the page is gone must not put its key anywhere.
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  const toggle = (topic: Topic) =>
    setTopics((now) => (now.includes(topic) ? now.filter((x) => x !== topic) : TOPICS.filter((x) => x === topic || now.includes(x))));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const key = await createKey({ name: name.trim(), topics, origins: parseOrigins(origins), expiresDays: days.trim() ? Number(days) : null, base });
      // The new row is listed even when its key is dropped, so it can still be revoked.
      void qc.invalidateQueries({ queryKey: keyQueries.list });
      if (!alive.current) return;
      onCreated(key);
      setName("");
    } catch (err) {
      if (alive.current) setError(errorText(err));
    } finally {
      if (alive.current) setBusy(false);
    }
  };

  return (
    <form aria-label={t("connections.newKey")} className="grid grid-cols-1 gap-3 md:grid-cols-2" onSubmit={(e) => void submit(e)}>
      <label className="flex flex-col gap-1">{t("connections.name")}
        <input className="input" autoComplete="off" required maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="flex flex-col gap-1">{t("connections.expires")}
        <input className="input" type="number" min={1} max={3650} inputMode="numeric" autoComplete="off" placeholder={t("connections.expiresNever")} value={days} onChange={(e) => setDays(e.target.value)} />
      </label>
      <fieldset className="flex flex-wrap gap-3">
        <legend className="mb-1">{t("connections.topics")}</legend>
        {TOPICS.map((topic) => (
          <label key={topic} className="flex items-center gap-1">
            <input type="checkbox" checked={topics.includes(topic)} onChange={() => toggle(topic)} />{topic}
          </label>
        ))}
      </fieldset>
      <div className="flex flex-col gap-1">
        <label className="flex flex-col gap-1">{t("connections.origins")}
          <textarea className="input min-h-[4.5rem]" autoComplete="off" spellCheck={false} value={origins} onChange={(e) => setOrigins(e.target.value)} />
        </label>
        <span className="text-muted">{t("connections.originsHint")}</span>
      </div>
      <div className="flex items-center gap-3 md:col-span-2">
        <button type="submit" className="btn btn-primary" disabled={busy || topics.length === 0 || !name.trim()}>{busy ? t("connections.creating") : t("connections.create")}</button>
        <div aria-live="polite" className="text-bad whitespace-pre-wrap">{error}</div>
      </div>
    </form>
  );
}

const list = (items: string[], none: string) => (items.length ? items.join(", ") : none);
const STATE_KIND = { active: "up", revoked: "down", expired: "warn" } as const;

function Keys() {
  const { t } = useI18n();
  const qc = useQueryClient();
  const keys = useExportKeys();
  const [open, setOpen] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const rows = keys.data ?? [];

  const revoke = async (ask: string, call: () => Promise<RevokeResult>) => {
    if (!window.confirm(ask)) return;
    setMessage("");
    setError("");
    try {
      const done = await call();
      setMessage(t("connections.revoked", { n: done.revoked }));
    } catch (err) {
      setError(errorText(err));
    }
    await qc.invalidateQueries({ queryKey: keyQueries.list });
    await qc.invalidateQueries({ queryKey: ["export-key"] });
  };

  const columns = ["name", "ends", "topics", "origins", "state", "created", "expires", "lastUsed", "lastIp", "lastOrigin", "uses"] as const;
  return (
    <section aria-label={t("connections.keys")} className="card flex flex-col gap-3 p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-semibold">{t("connections.keys")}</h2>
        <button className="btn" disabled={!rows.some((k) => k.state === "active")} onClick={() => void revoke(t("connections.revokeAllConfirm"), revokeAll)}>{t("connections.revokeAll")}</button>
      </div>
      <div aria-live="polite">
        {message && <p className="text-good">{message}</p>}
        {error && <p className="text-bad whitespace-pre-wrap">{error}</p>}
      </div>
      {keys.isLoading ? <Loading /> : keys.isError ? <p className="text-bad">{errorText(keys.error)}</p> : rows.length === 0 ? <Empty>{t("connections.noKeys")}</Empty> : (
        <div className="overflow-auto">
          <table className="grid" aria-label={t("connections.keys")}>
            <thead><tr>{columns.map((c) => <th key={c}>{t(`connections.col.${c}`)}</th>)}<th /></tr></thead>
            <tbody>
              {rows.map((k) => (
                <tr key={k.id} className={open === k.id ? "bg-accent-bg" : ""}>
                  <td><button type="button" className="underline-offset-2 hover:underline" aria-label={t("connections.openClients", { name: k.name })} onClick={() => setOpen(open === k.id ? null : k.id)}>{k.name}</button></td>
                  <KeyCells row={k} />
                  <td>{k.state === "active" && <button className="btn btn-sm" aria-label={t("connections.revokeOne", { name: k.name })} onClick={() => void revoke(t("connections.revokeConfirm", { name: k.name }), () => revokeKey(k.id))}>{t("connections.revoke")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <Clients id={open} />}
    </section>
  );
}

function KeyCells({ row }: { row: ExportKeyRow }) {
  const { t } = useI18n();
  const none = t("connections.none");
  return (
    <>
      <td className="code whitespace-nowrap">{maskedKey(row.hint)}</td>
      <td>{list(row.topics, none)}</td>
      <td>{list(row.origins, none)}</td>
      <td><Badge kind={STATE_KIND[row.state]}>{t(`connections.state.${row.state}`)}</Badge></td>
      <td className="whitespace-nowrap">{row.created_at}</td>
      <td className="whitespace-nowrap">{row.expires_at ?? t("connections.never")}</td>
      <td className="whitespace-nowrap">{row.last_used_at ?? none}</td>
      <td>{row.last_ip ?? none}</td>
      <td>{row.last_origin || none}</td>
      <td className="text-right tabular-nums">{row.use_count}</td>
    </>
  );
}

function Clients({ id }: { id: string }) {
  const { t } = useI18n();
  const detail = useExportKey(id);
  if (detail.isLoading) return <Loading />;
  if (detail.isError) return <p className="text-bad">{errorText(detail.error)}</p>;
  const uses = detail.data?.uses ?? [];
  const cols = ["address", "origin", "userAgent", "route", "firstSeen", "lastSeen", "count"] as const;
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold">{t("connections.clientsOf", { name: detail.data?.name ?? id })}</h3>
      {uses.length === 0 ? <Empty>{t("connections.noClients")}</Empty> : (
        <DataTable columns={cols.map((c) => t(`connections.use.${c}`))} rows={uses.map((u) => [u.ip, u.origin, u.user_agent, u.route, u.first_seen, u.last_seen, u.count])} />
      )}
    </div>
  );
}
