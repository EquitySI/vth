import { Code2, Database, FlaskConical, History, Home, Moon, Sun, SlidersHorizontal } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { JobsTray } from "./JobsTray";

const NAV = [
  { to: "/", label: "Overview", icon: Home },
  { to: "/alphas", label: "Alphas", icon: Code2 },
  { to: "/optimize", label: "Optimize", icon: FlaskConical },
  { to: "/runs", label: "Runs", icon: History },
  { to: "/datasets", label: "Datasets", icon: Database },
  { to: "/profiles", label: "Profiles", icon: SlidersHorizontal },
];

export function Layout() {
  const [theme, setTheme] = useState(() => localStorage.getItem("vt-theme") ?? "dark");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("vt-theme", theme);
  }, [theme]);

  return (
    <div className="flex h-full">
      <nav className="flex w-56 shrink-0 flex-col overflow-auto border-r border-line bg-panel p-3">
        <div className="mb-4 px-2 text-base font-semibold">VectorTrading</div>
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === "/"}
            className={({ isActive }) =>
              `mb-0.5 flex items-center gap-2 rounded-md px-2 py-1.5 text-sm ${
                isActive ? "bg-panel2 text-accent" : "text-muted hover:text-fg"
              }`
            }
          >
            <Icon size={15} /> {label}
          </NavLink>
        ))}
        <JobsTray />
        <button
          className="btn mt-auto justify-center"
          onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
        >
          {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />} Theme
        </button>
      </nav>
      <main className="min-w-0 flex-1 overflow-auto">
        <Outlet />
      </main>
    </div>
  );
}

export function Page({ title, actions, children }: { title: string; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="p-5">
      <div className="mb-4 flex items-center justify-between">
        <h1 className="text-lg font-semibold">{title}</h1>
        <div className="flex gap-2">{actions}</div>
      </div>
      {children}
    </div>
  );
}
