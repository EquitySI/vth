import { Check, Clipboard, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { errorText } from "../api/cli";
import {
  checkCli, checkCommit, checkFolder, checkUrl, listPlugins, pluginCommand, type CommandSource, type PluginAction,
  type PluginItem, type PluginList, type PluginSource, type PluginStatus,
} from "../api/plugins";
import { Page } from "../components/Layout";
import { Badge, Empty, Loading } from "../components/ui";
import { rich, useI18n, type Translate } from "../lib/i18n";

/** Plugins (Spec 37): what `vth plugins list` reports, and the commands a person copies into a
 *  terminal. The page sends `plugins list` on load and on Refresh, and nothing else; it never runs
 *  a change. Every value from the list is shown as text. */
export function Plugins() {
  const { t } = useI18n();
  const [list, setList] = useState<PluginList | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  // Only the latest request may set the state, and none after the page is gone.
  const latest = useRef(0);
  const load = useCallback(() => {
    const id = ++latest.current;
    setLoading(true);
    listPlugins().then(
      (data) => { if (id === latest.current) { setList(data); setError(""); setLoading(false); } },
      (e: unknown) => { if (id === latest.current) { setError(errorText(e)); setLoading(false); } },
    );
  }, []);
  useEffect(() => {
    load();
    return () => { latest.current = -1; };
  }, [load]);
  return (
    <Page
      title={t("plugins.title")}
      sub={t("plugins.sub")}
      actions={
        <button type="button" className="btn" title={t("plugins.refreshTitle")} disabled={loading} onClick={load}>
          <RefreshCw size={13} /> {t("plugins.refresh")}
        </button>
      }
    >
      {error && <p role="alert" className="text-bad">{t("plugins.failed", { error })}</p>}
      {list === null ? (loading ? <Loading label={t("plugins.loading")} /> : null) : <Listing list={list} />}
    </Page>
  );
}

function Listing({ list }: { list: PluginList }) {
  const { t } = useI18n();
  const terminal = list.changes === "terminal";
  const cli = terminal ? checkCli(list.cli) : null;
  return (
    <>
      <section className="card flex flex-col gap-2 p-4" aria-label={t("plugins.title")}>
        {list.changes === "none" && <p className="text-warn">{t("plugins.frozen")}</p>}
        {list.changes === "by_hand" && <p>{rich(t("plugins.byHand"))}</p>}
        {terminal && <p>{t("plugins.howTo")}</p>}
        {list.changes !== "none" && <p><strong>{t("plugins.afterChange")}</strong> {t("plugins.restart")}</p>}
        <p className="text-muted">{t("plugins.trust")}</p>
        {terminal && cli === "vth" && <p className="text-warn">{rich(t("plugins.cliFallback"))}</p>}
        {terminal && cli === null && (
          <>
            <p className="text-warn">{rich(t("plugins.cliRefused"))}</p>
            <pre className="code whitespace-pre-wrap break-all"><bdi>{list.cli}</bdi></pre>
          </>
        )}
      </section>
      {list.items.length === 0 && <Empty>{t("plugins.empty")}</Empty>}
      {list.items.map((item) => <Item key={item.name} item={item} cli={cli} />)}
    </>
  );
}

const STATUS_KIND: Record<PluginStatus, "up" | "down" | ""> = { ok: "up", broken: "down", not_installed: "" };

function sourceText(t: Translate, source: PluginSource | null): string {
  if (source === null) return t("plugins.sourceIndex");
  if (source.kind === "git") return t("plugins.sourceGit", { url: source.url, commit: (source.commit ?? "").slice(0, 12) });
  if (source.kind === "folder") return t(source.editable ? "plugins.sourceEditable" : "plugins.sourceFolder", { path: source.path });
  return t("plugins.sourceOther", { url: source.url });
}

function Item({ item, cli }: { item: PluginItem; cli: string | null }) {
  const { t } = useI18n();
  const status = STATUS_KIND[item.status] === undefined ? "not_installed" : item.status;
  return (
    <section aria-label={item.name} className="card flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold"><bdi>{item.name}</bdi></h2>
        <Badge><bdi>{item.kind}</bdi></Badge>
        <Badge kind={STATUS_KIND[status]}>{t(`plugins.status.${status}`)}</Badge>
      </div>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted">{t("plugins.version")}</dt>
        <dd><bdi>{item.version ?? "—"}</bdi></dd>
        {item.installed && (
          <>
            <dt className="text-muted">{t("plugins.source")}</dt>
            <dd className="break-all"><bdi>{sourceText(t, item.source)}</bdi></dd>
          </>
        )}
        <dt className="text-muted">{t("plugins.provides")}</dt>
        <dd className="break-all"><bdi>{item.provides.length ? item.provides.join(", ") : t("plugins.none")}</bdi></dd>
        {item.error && (
          <>
            <dt className="text-muted">{t("plugins.error")}</dt>
            <dd><pre className="code whitespace-pre-wrap break-all text-bad"><bdi>{item.error}</bdi></pre></dd>
          </>
        )}
      </dl>
      {cli !== null && (item.installed ? <Installed item={item} cli={cli} /> : <Install item={item} cli={cli} />)}
    </section>
  );
}

function Install({ item, cli }: { item: PluginItem; cli: string }) {
  const { t } = useI18n();
  const [from, setFrom] = useState<"url" | "folder">("url");
  const [url, setUrl] = useState("");
  const [commit, setCommit] = useState("");
  const [folder, setFolder] = useState("");
  const urlBad = url !== "" && checkUrl(url) === null;
  const commitBad = commit !== "" && checkCommit(commit) === null;
  const folderBad = folder !== "" && checkFolder(folder) === null;
  const source: CommandSource | null =
    from === "url" ? (url === "" ? null : { url, commit }) : folder === "" ? null : { path: folder };
  const command = source === null ? null : pluginCommand(cli, "install", item.name, source);
  const id = `plugin-${item.name}`;
  return (
    <div className="flex flex-col gap-2 border-t border-line pt-3">
      <h3 className="font-semibold">{t("plugins.install")}</h3>
      <div className="seg self-start" role="group" aria-label={t("plugins.from")}>
        {(["url", "folder"] as const).map((k) => (
          <button key={k} type="button" className={from === k ? "on" : ""} aria-pressed={from === k} onClick={() => setFrom(k)}>
            {t(k === "url" ? "plugins.fromUrl" : "plugins.fromFolder")}
          </button>
        ))}
      </div>
      {from === "url" ? (
        <>
          <Field id={`${id}-url`} label={t("plugins.url")} placeholder={t("plugins.urlPlaceholder")} value={url} onChange={setUrl} refused={urlBad ? t("plugins.urlRefused") : ""} />
          <Field id={`${id}-commit`} label={t("plugins.commit")} placeholder={t("plugins.commitPlaceholder")} value={commit} onChange={setCommit} refused={commitBad ? t("plugins.commitRefused") : ""} />
          {commit === "" && <p className="text-muted">{t("plugins.noCommit")}</p>}
        </>
      ) : (
        <Field id={`${id}-folder`} label={t("plugins.folder")} placeholder={t("plugins.folderPlaceholder")} value={folder} onChange={setFolder} refused={folderBad ? t("plugins.folderRefused") : ""} />
      )}
      {source === null && <p className="text-muted">{t("plugins.needSource")}</p>}
      {command !== null && <Command action="install" name={item.name} command={command} />}
    </div>
  );
}

function Installed({ item, cli }: { item: PluginItem; cli: string }) {
  const { t } = useI18n();
  const [commit, setCommit] = useState("");
  const git = item.source?.kind === "git";
  const updatable = git || (item.source?.kind === "folder" && !item.source.editable);
  const commitBad = commit !== "" && checkCommit(commit) === null;
  const update = updatable ? pluginCommand(cli, "update", item.name, git ? { commit } : null) : null;
  const remove = pluginCommand(cli, "remove", item.name, null);
  return (
    <div className="flex flex-col gap-2 border-t border-line pt-3">
      <h3 className="font-semibold">{t("plugins.update")}</h3>
      {updatable ? (
        <>
          {git && <Field id={`plugin-${item.name}-update-commit`} label={t("plugins.updateCommit")} placeholder={t("plugins.commitPlaceholder")} value={commit} onChange={setCommit} refused={commitBad ? t("plugins.commitRefused") : ""} />}
          {update !== null && <Command action="update" name={item.name} command={update} />}
        </>
      ) : (
        <p className="text-muted">{t("plugins.noUpdate")}</p>
      )}
      <h3 className="font-semibold">{t("plugins.remove")}</h3>
      {remove !== null && <Command action="remove" name={item.name} command={remove} />}
    </div>
  );
}

function Field({ id, label, placeholder, value, onChange, refused }: {
  id: string; label: string; placeholder: string; value: string; onChange: (v: string) => void; refused: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-muted">{label}</label>
      <input
        id={id}
        className="input code"
        spellCheck={false}
        autoComplete="off"
        autoCapitalize="off"
        placeholder={placeholder}
        value={value}
        aria-invalid={refused !== ""}
        onChange={(e) => onChange(e.target.value)}
      />
      {refused && <p role="alert" className="text-bad">{refused}</p>}
    </div>
  );
}

/** One command: the text shown is the text copied. */
function Command({ action, name, command }: { action: PluginAction; name: string; command: string }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="flex items-start gap-2">
      <pre data-testid={`command-${action}-${name}`} className="code min-w-0 flex-1 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-line bg-panel2 p-2">{command}</pre>
      <button type="button" className="btn btn-sm shrink-0" aria-label={t("plugins.copyCommand", { action: t(`plugins.${action}`), name })} onClick={() => void copy()}>
        {copied ? <Check size={12} /> : <Clipboard size={12} />} {copied ? t("common.copied") : t("common.copy")}
      </button>
    </div>
  );
}
