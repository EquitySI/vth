import type { ShellView } from "../../design/contract/workspace";
import { LANGUAGES, type Lang, type MenuGroup } from "../../design/primitives";

// The system menu at the bottom left: the pages that are about the PC and the app themselves, the theme, the
// language and, when there is one, the update. The app's menu has only the theme and the language.

export type ThemeChoice = ShellView["theme"];

export type SystemPick =
  | { type: "open"; address: string }
  | { type: "theme"; theme: ThemeChoice }
  | { type: "language"; lang: Lang }
  | { type: "palette" }
  | { type: "slow" };

const THEMES: { id: ThemeChoice; label: string }[] = [
  { id: "auto", label: "Auto" },
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
];

export interface SystemMenu {
  /** "workstation · vth 0.3.0", or what is not known of it. */
  header: string;
  groups: MenuGroup[];
  /** On the menu's button: something in it waits. */
  badge: string | undefined;
}

/** A switch for the design review only, not part of the product: whether the mock answers slowly. */
export interface ReviewAid {
  slow: boolean;
  onSlow: (on: boolean) => void;
}

export function systemMenu(
  data: ShellView | null,
  theme: ThemeChoice,
  lang: Lang,
  platform: "pc" | "app",
  review?: ReviewAid,
  /** Whether the screen of a page exists: a page whose screen is not built yet is left out of the menu. */
  has: (address: string) => boolean = () => true,
): SystemMenu {
  const pc = platform === "pc";
  const code = pc && (data?.remote.pending_codes ?? 0) > 0;
  const update = pc && data?.update?.available ? data.update.latest : null;
  // The app has no page of the web to open from here (it has Chat and Agents): its menu is the theme and the language.
  // Jobs is reached from the Workers page and the top bar's Jobs, not from this menu.
  const all: MenuGroup["items"] = pc
    ? [
        { id: "open:/settings", label: "Settings", icon: "settings" },
        { id: "open:/devices", label: "Devices", icon: "phone" as const, hint: code ? "Pairing code" : undefined },
        { id: "open:/workers", label: "Workers", icon: "server" as const },
        { id: "open:/plugins", label: "Plugin manager", icon: "puzzle" as const },
        { id: "open:/tutorial", label: "Tutorial", icon: "book" as const },
      ]
    : [];
  const pages = all.filter((item) => has(item.id.slice("open:".length)));
  const groups: MenuGroup[] = [
    ...(pages.length > 0 ? [{ id: "pages", items: pages }] : []),
    ...(pc ? [{ id: "find", items: [{ id: "palette", label: "Command palette", icon: "search" as const, hint: "Ctrl K" }] }] : []),
    { id: "theme", label: "Theme", items: THEMES.map(({ id, label }) => ({ id: `theme:${id}`, label, checked: theme === id })) },
    { id: "language", label: "Language", items: LANGUAGES.map(({ value, label }) => ({ id: `language:${value}`, label, checked: lang === value })) },
    ...(update ? [{ id: "update", items: [{ id: "update", label: `Update to ${update}`, icon: "download" as const }] }] : []),
    ...(review ? [{ id: "review", label: "Design review aid", items: [{ id: "slow", label: "Slow answers", checked: review.slow }] }] : []),
  ];
  const version = data?.server.version;
  return {
    header: data ? [data.server_name, version ? `vth ${version}` : "not answering"].filter(Boolean).join(" · ") : "Reading the PC's state",
    groups,
    badge: update ? "Update" : code ? "Code" : undefined,
  };
}

/** What a pick of the menu asks for. The update is run from Settings. */
export function systemPick(id: string): SystemPick | null {
  if (id.startsWith("open:")) {
    return { type: "open", address: id.slice("open:".length) };
  }
  if (id === "update") {
    return { type: "open", address: "/settings" };
  }
  if (id === "slow") {
    return { type: "slow" };
  }
  if (id === "palette") {
    return { type: "palette" };
  }
  const language = LANGUAGES.find((choice) => id === `language:${choice.value}`);
  if (language) {
    return { type: "language", lang: language.value };
  }
  const theme = THEMES.find((choice) => id === `theme:${choice.id}`);
  return theme ? { type: "theme", theme: theme.id } : null;
}
