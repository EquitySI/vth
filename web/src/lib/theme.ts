import { useEffect, useState } from "react";

export type Pref = "auto" | "light" | "dark";
const KEY = "vt-theme";

/** What was picked and the browser did not keep (its storage is blocked or full): it counts until the page closes. */
let unkept: Pref | null = null;

const read = (): Pref => {
  if (unkept !== null) return unkept;
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : "auto";
  } catch {
    return "auto";
  }
};

/** Auto follows the system (no attribute); light and dark are explicit and remembered. */
export function applyTheme(pref: Pref): void {
  if (pref === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", pref);
  try {
    if (pref === "auto") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, pref);
    unkept = null;
  } catch {
    unkept = pref;
  }
  window.dispatchEvent(new Event("vt-theme"));
}

export function useThemePref(): [Pref, (p: Pref) => void] {
  const [pref, setPref] = useState<Pref>(read);
  useEffect(() => {
    const sync = () => setPref(read());
    window.addEventListener("vt-theme", sync);
    return () => window.removeEventListener("vt-theme", sync);
  }, []);
  return [pref, (p) => { setPref(p); applyTheme(p); }];
}

/** "light" or "dark" as shown now (Auto resolved through the system); charts re-create when it changes. */
export function useResolvedTheme(): "light" | "dark" {
  const resolve = (): "light" | "dark" => {
    const set = document.documentElement.getAttribute("data-theme");
    if (set === "light" || set === "dark") return set;
    return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
  };
  const [t, setT] = useState(resolve);
  useEffect(() => {
    const sync = () => setT(resolve());
    const mq = window.matchMedia?.("(prefers-color-scheme: light)");
    window.addEventListener("vt-theme", sync);
    mq?.addEventListener("change", sync);
    return () => { window.removeEventListener("vt-theme", sync); mq?.removeEventListener("change", sync); };
  }, []);
  return t;
}
