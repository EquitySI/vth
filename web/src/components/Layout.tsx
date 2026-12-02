import { useQueryClient } from "@tanstack/react-query";
import {
  Bot, BookOpen,
  Code2, Database, FlaskConical, History, Home, Layers, Link2, Monitor, Moon, Network, PanelLeftClose, PanelLeftOpen, RefreshCw,
  Plug, Puzzle, Radio, SlidersHorizontal, Sun, ArrowUpCircle, Link as LinkIcon,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { versionInfo } from "../api/commands";
import { useJobs } from "../api/jobs";
import { LOCALES, useI18n, type Locale, type MessageKey } from "../lib/i18n";
import { useThemePref, type Pref } from "../lib/theme";
import { JobsTray } from "./JobsTray";
import { UpdateDialog, useInstalling, useUpdateCheck } from "./UpdateDialog";
import { BotDock } from "./dock/BotDock";
import { DockNavBots } from "./dock/DockNavBots";
import { useDockState } from "./dock/useDockState";
import { usePageContext } from "./dock/usePageContext";

const NAV: { to: string; label: MessageKey; icon: typeof Home }[] = [
  { to: "/", label: "nav.overview", icon: Home },
  { to: "/alphas", label: "nav.alphas", icon: Code2 },
  { to: "/optimize", label: "nav.optimize", icon: FlaskConical },
  { to: "/runs", label: "nav.runs", icon: History },
  { to: "/paper", label: "nav.paper", icon: Radio },
  { to: "/connectors", label: "nav.connectors", icon: Plug },
  { to: "/plugins", label: "nav.plugins", icon: Puzzle },
  { to: "/connections", label: "nav.connections", icon: Link2 },
  { to: "/ohlcv", label: "nav.ohlcv", icon: Layers },
  { to: "/datasets", label: "nav.datasets", icon: Database },
  { to: "/profiles", label: "nav.profiles", icon: SlidersHorizontal },
  { to: "/bots", label: "nav.bots", icon: Network },
  { to: "/chat", label: "nav.chat", icon: Bot },
  { to: "/tutorial", label: "nav.tutorial", icon: BookOpen },
];
const THEMES: { id: Pref; label: MessageKey; icon: typeof Sun }[] = [
  { id: "auto", label: "topbar.themeAuto", icon: Monitor },
  { id: "light", label: "topbar.themeLight", icon: Sun },
  { id: "dark", label: "topbar.themeDark", icon: Moon },
];
// Language names are shown in their own language in every locale.
const LANGUAGES: Record<Locale, { short: string; name: string }> = {
  en: { short: "EN", name: "English" },
  vi: { short: "VI", name: "Tiếng Việt" },
};

const useClock = () => {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(t); }, []);
  return now.toLocaleTimeString("en-GB");
};

/** The address of the page, path and query: the part the dock sends as context. A click copies it. */
function PageUrl() {
  const { t } = useI18n();
  const { url } = usePageContext();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <button type="button" className="chip max-w-[26rem] min-w-0 font-mono" title={t("dock.copyUrl")} aria-label={t("dock.copyUrl")} onClick={() => void copy()} data-testid="page-url">
      <LinkIcon size={11} className="shrink-0" />
      <span className="truncate">{copied ? t("common.copied") : url}</span>
    </button>
  );
}

function TopBar() {
  const jobs = useJobs();
  const qc = useQueryClient();
  const [theme, setTheme] = useThemePref();
  const { locale, setLocale, t } = useI18n();
  const clock = useClock();
  const loc = useLocation();
  const here = NAV.find((n) => (n.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(n.to)));
  const health = useQuery({ queryKey: ["health"], queryFn: versionInfo, refetchInterval: 15_000, retry: false });
  const running = jobs.filter((j) => j.state === "running" || j.state === "queued");
  const live = running.filter((j) => j.kind === "live").length;
  const busy = running.length - live;
  const update = useUpdateCheck();
  const installing = useInstalling();
  const [updateOpen, setUpdateOpen] = useState(false);
  const current = update.data?.current ?? health.data?.version;
  const newer = update.data?.available ? update.data.latest : null;
  // The dialog sits beside the header: its backdrop blur would clip a fixed overlay inside it.
  return (
    <>
    <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-line bg-bg/90 px-6 py-2.5 backdrop-blur">
      <div className="min-w-0 flex-1 truncate text-muted">{here ? t(here.label) : "Vector Trading Harness"}</div>
      <PageUrl />
      <span className="chip" title={t("topbar.pbtAnswers")}><i className={`swatch !mr-0 ${health.isError ? "bg-bad" : "bg-good"}`} style={{ borderRadius: 99 }} /> {health.isError ? t("topbar.offline") : "vth"}</span>
      <button
        className={`chip ${newer || installing ? "on" : ""}`}
        title={newer ? t("update.availableTitle", { version: newer }) : t("update.check")}
        aria-label={newer ? t("update.button", { version: newer }) : t("update.check")}
        onClick={() => setUpdateOpen(true)}
      >
        <ArrowUpCircle size={12} /> {newer ? t("update.button", { version: newer }) : current ? `v${current}` : t("update.short")}
      </button>
      <span className={`chip ${live ? "on" : ""}`} title={t("topbar.liveTitle")}>{t("topbar.live", { n: live })}</span>
      <span className={`chip ${busy ? "on" : ""}`} title={t("topbar.jobsTitle")}>{t("topbar.jobs", { n: busy })}</span>
      <div className="seg" role="group" aria-label={t("topbar.language")}>
        {LOCALES.map((id) => (
          <button key={id} className={locale === id ? "on" : ""} title={LANGUAGES[id].name} aria-label={LANGUAGES[id].name} aria-pressed={locale === id} onClick={() => setLocale(id)}>{LANGUAGES[id].short}</button>
        ))}
      </div>
      <div className="seg" role="group" aria-label={t("topbar.theme")}>
        {THEMES.map(({ id, label, icon: Icon }) => (
          <button key={id} className={theme === id ? "on" : ""} title={t(label)} aria-label={t(label)} aria-pressed={theme === id} onClick={() => setTheme(id)}><Icon size={13} /></button>
        ))}
      </div>
      <button className="iconbtn border border-line" title={t("topbar.refreshTitle")} aria-label={t("topbar.refresh")} onClick={() => void qc.invalidateQueries()}><RefreshCw size={14} /></button>
      <span className="num w-[68px] text-right text-muted">{clock}</span>
    </header>
    {updateOpen && <UpdateDialog onClose={() => setUpdateOpen(false)} />}
    </>
  );
}

export function Layout() {
  const { t } = useI18n();
  const [slim, setSlim] = useState(() => { try { return localStorage.getItem("vt-rail") === "slim"; } catch { return false; } });
  const toggle = () => { setSlim(!slim); try { localStorage.setItem("vt-rail", slim ? "wide" : "slim"); } catch { /* ignore */ } };
  const loc = useLocation();
  const page = usePageContext();
  const [dock, patchDock] = useDockState();
  const [busyBot, setBusyBot] = useState<string | null>(null);
  // Setup runs before the CLI is ready, so there is nothing to talk to yet.
  const showDock = loc.pathname !== "/setup";
  return (
    <div className="flex h-full">
      <nav className={`flex shrink-0 flex-col overflow-auto border-r border-line bg-panel p-2.5 transition-[width] ${slim ? "w-[58px]" : "w-52"}`}>
        <div className="mb-3 flex items-center justify-between px-1.5 pt-1">
          {!slim && <div className="flex items-center gap-2 font-semibold"><i className="inline-block h-2.5 w-2.5 rounded-[3px] bg-accent" />Vector Trading Harness</div>}
          <button className="iconbtn" onClick={toggle} aria-label={slim ? t("nav.expand") : t("nav.collapse")}>{slim ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}</button>
        </div>
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === "/"}
            title={t(label)}
            className={({ isActive }) => `mb-0.5 flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 ${slim ? "justify-center" : ""} ${isActive ? "bg-accent-bg text-fg" : "text-muted hover:bg-hover hover:text-fg"}`}
          >
            <Icon size={15} /> {!slim && t(label)}
          </NavLink>
        ))}
        {showDock && <DockNavBots slim={slim} active={dock.open ? dock.bot : null} busyBot={busyBot} onOpen={(bot) => patchDock({ open: true, bot })} />}
        {!slim && <JobsTray />}
      </nav>
      <main className="min-w-0 flex-1 overflow-auto">
        <TopBar />
        <Outlet />
      </main>
      {showDock && <BotDock state={dock} patch={patchDock} page={page} onBusyChange={setBusyBot} />}
    </div>
  );
}

export function Page({ title, actions, children, sub }: { title: string; actions?: React.ReactNode; children: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-4 px-6 pb-16 pt-5">
      <div className="pagehead flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1>{title}</h1>
          {sub && <p className="mt-0.5 text-muted">{sub}</p>}
        </div>
        <div className="flex flex-wrap gap-2">{actions}</div>
      </div>
      {children}
    </div>
  );
}
