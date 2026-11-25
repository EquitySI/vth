import { useQueryClient } from "@tanstack/react-query";
import {
  Bot, BookOpen,
  Code2, Database, FlaskConical, History, Home, Layers, Monitor, Moon, Network, PanelLeftClose, PanelLeftOpen, RefreshCw,
  Plug, Radio, SlidersHorizontal, Sun,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { versionInfo } from "../api/commands";
import { useJobs } from "../api/jobs";
import { useThemePref, type Pref } from "../lib/theme";
import { JobsTray } from "./JobsTray";

const NAV = [
  { to: "/", label: "Overview", icon: Home },
  { to: "/alphas", label: "Alphas", icon: Code2 },
  { to: "/optimize", label: "Optimize", icon: FlaskConical },
  { to: "/runs", label: "Runs", icon: History },
  { to: "/paper", label: "Paper", icon: Radio },
  { to: "/connectors", label: "Connectors", icon: Plug },
  { to: "/ohlcv", label: "OHLCV store", icon: Layers },
  { to: "/datasets", label: "Datasets", icon: Database },
  { to: "/profiles", label: "Profiles", icon: SlidersHorizontal },
  { to: "/bots", label: "Bots", icon: Network },
  { to: "/chat", label: "Agent Chat", icon: Bot },
  { to: "/tutorial", label: "Tutorial", icon: BookOpen },
];
const THEMES: { id: Pref; label: string; icon: typeof Sun }[] = [
  { id: "auto", label: "Auto (follow the system)", icon: Monitor },
  { id: "light", label: "Light", icon: Sun },
  { id: "dark", label: "Dark", icon: Moon },
];

const useClock = () => {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(t); }, []);
  return now.toLocaleTimeString("en-GB");
};

function TopBar() {
  const jobs = useJobs();
  const qc = useQueryClient();
  const [theme, setTheme] = useThemePref();
  const clock = useClock();
  const loc = useLocation();
  const here = NAV.find((n) => (n.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(n.to)));
  const health = useQuery({ queryKey: ["health"], queryFn: versionInfo, refetchInterval: 15_000, retry: false });
  const running = jobs.filter((j) => j.state === "running" || j.state === "queued");
  const live = running.filter((j) => j.kind === "live").length;
  const busy = running.length - live;
  return (
    <header className="sticky top-0 z-20 flex items-center gap-3 border-b border-line bg-bg/90 px-6 py-2.5 backdrop-blur">
      <div className="min-w-0 flex-1 truncate text-muted">{here?.label ?? "VectorTrading"}</div>
      <span className="chip" title="pbt answers"><i className={`swatch !mr-0 ${health.isError ? "bg-bad" : "bg-good"}`} style={{ borderRadius: 99 }} /> {health.isError ? "offline" : "pbt"}</span>
      <span className={`chip ${live ? "on" : ""}`} title="Realtime feeds running">● live {live}</span>
      <span className={`chip ${busy ? "on" : ""}`} title="Downloads, backtests and other jobs running">jobs {busy}</span>
      <div className="seg" role="group" aria-label="Theme">
        {THEMES.map(({ id, label, icon: Icon }) => (
          <button key={id} className={theme === id ? "on" : ""} title={label} aria-label={label} aria-pressed={theme === id} onClick={() => setTheme(id)}><Icon size={13} /></button>
        ))}
      </div>
      <button className="iconbtn border border-line" title="Refresh every list" aria-label="Refresh" onClick={() => void qc.invalidateQueries()}><RefreshCw size={14} /></button>
      <span className="num w-[68px] text-right text-muted">{clock}</span>
    </header>
  );
}

export function Layout() {
  const [slim, setSlim] = useState(() => { try { return localStorage.getItem("vt-rail") === "slim"; } catch { return false; } });
  const toggle = () => { setSlim(!slim); try { localStorage.setItem("vt-rail", slim ? "wide" : "slim"); } catch { /* ignore */ } };
  return (
    <div className="flex h-full">
      <nav className={`flex shrink-0 flex-col overflow-auto border-r border-line bg-panel p-2.5 transition-[width] ${slim ? "w-[58px]" : "w-52"}`}>
        <div className="mb-3 flex items-center justify-between px-1.5 pt-1">
          {!slim && <div className="flex items-center gap-2 font-semibold"><i className="inline-block h-2.5 w-2.5 rounded-[3px] bg-accent" />VectorTrading</div>}
          <button className="iconbtn" onClick={toggle} aria-label={slim ? "Expand the menu" : "Collapse the menu"}>{slim ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}</button>
        </div>
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === "/"}
            title={label}
            className={({ isActive }) => `mb-0.5 flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 ${slim ? "justify-center" : ""} ${isActive ? "bg-accent-bg text-fg" : "text-muted hover:bg-hover hover:text-fg"}`}
          >
            <Icon size={15} /> {!slim && label}
          </NavLink>
        ))}
        {!slim && <JobsTray />}
      </nav>
      <main className="min-w-0 flex-1 overflow-auto">
        <TopBar />
        <Outlet />
      </main>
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
