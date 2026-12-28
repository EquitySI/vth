import { useEffect, useEffectEvent, useState } from "react";
import { run } from "../../api/cli";
import type { CatalogItem } from "../../api/plugins";
import { Menu, Notice } from "../../design/primitives";
import { isBuiltIn, spelled, type InstalledRow } from "./model";

// The starter groups of the Plugins page (Spec 37 section 16): one button picks a group, and the review of today opens
// for each of its plugins that is not installed, one after the other. Each review is its own yes; closing one before
// its change ran ends the round. Which plugin is in which group is the list of the core (`plugins list`).

/** A plugin of a starter group, as `vth plugins list` gives it. */
export interface StarterRow {
  plugin: string;
  group: string;
}

/** The groups in the order of the core, with their words. */
export const STARTER_GROUPS: readonly { id: string; label: string }[] = [
  { id: "crypto", label: "Crypto" },
  { id: "vietnam", label: "Vietnam" },
  { id: "global", label: "Global markets" },
  { id: "execution", label: "Order execution" },
];

export const readStarters = async (): Promise<StarterRow[]> => (await run<{ starter?: StarterRow[] }>(["plugins", "list", "--json"])).starter ?? [];

/** The plugins that came with the desktop app, by the name `vth plugins list` gives them. */
export const readIncluded = async (): Promise<string[]> =>
  ((await run<{ items: { name: string; included?: boolean }[] }>(["plugins", "list", "--json"])).items ?? []).filter((item) => item.included).map((item) => item.name);

/** Every plugin `vth plugins list` knows on this machine: the packages, the profiles and the datasets. It has no page. */
export const readInstalled = async (): Promise<InstalledRow[]> => (await run<{ items?: InstalledRow[] }>(["plugins", "list", "--json"])).items ?? [];

/** The names of `readIncluded` in the desktop app, and none elsewhere. A list that does not load marks nothing. */
export function useIncluded(inApp: boolean, read: () => Promise<string[]>): string[] {
  const [names, setNames] = useState<string[]>([]);
  const load = useEffectEvent(() => read());
  useEffect(() => {
    if (inApp) {
      load().then(setNames, () => undefined);
    }
  }, [inApp]);
  return names;
}

/** The catalog items with a mark on those that came with the app. */
export function markIncluded(items: readonly CatalogItem[], names: readonly string[]): CatalogItem[] {
  const known = new Set(names.map(spelled));
  return items.map((item) => (known.has(spelled(item.id)) ? { ...item, included: true } : item));
}

/** The plugins of a group: the catalog items to install, and how many the catalog does not list yet. */
export function groupPlan(rows: readonly StarterRow[], items: readonly CatalogItem[], group: string): { items: CatalogItem[]; unlisted: number } {
  const wanted = rows.filter((row) => row.group === group);
  const found = wanted.flatMap((row) => items.find((item) => spelled(item.id) === spelled(row.plugin)) ?? []);
  return { items: found.filter((item) => !item.installed && !isBuiltIn(item)), unlisted: wanted.length - found.length };
}

interface Said {
  tone: "info" | "danger";
  title: string;
  text: string;
}

export interface Starter {
  said: Said | null;
  dismiss: () => void;
  pick: (group: string) => Promise<void>;
  /** The review of a plugin closed: the next one of the group after a change that worked, else the end of the round. */
  next: (worked: boolean) => CatalogItem | null;
}

export interface StarterProps {
  items: readonly CatalogItem[];
  read: () => Promise<StarterRow[]>;
  /** Whether this page can change the item; one it cannot is installed with the command. */
  clickable: (item: CatalogItem) => boolean;
  /** Open the review of an item. */
  open: (item: CatalogItem) => void;
}

export function useStarter({ items, read, clickable, open }: StarterProps): Starter {
  const [said, setSaid] = useState<Said | null>(null);
  const [left, setLeft] = useState<string[]>([]);
  const pick = (group: string) => {
    setSaid(null);
    return read().then(
        (rows) => {
          const plan = groupPlan(rows, items, group);
          const [first, ...rest] = plan.items;
          if (!first) {
            setSaid({
              tone: "info",
              title: "Nothing to install in this group",
              text: plan.unlisted > 0 ? "Its other plugins are not in the catalog yet." : "All its plugins are here.",
            });
          } else if (!plan.items.every(clickable)) {
            setSaid({ tone: "info", title: "Install this group in a terminal on this PC", text: `vth plugins install --starter ${group}` });
          } else {
            setLeft(rest.map((item) => item.id));
            open(first);
          }
        },
        (error: unknown) => setSaid({ tone: "danger", title: "The starter groups did not load", text: error instanceof Error ? error.message : "The PC did not answer." }),
      );
  };
  const next = (worked: boolean): CatalogItem | null => {
    const found = worked ? left.flatMap((id) => items.find((item) => item.id === id && !item.installed) ?? []) : [];
    setLeft(found.slice(1).map((item) => item.id));
    return found[0] ?? null;
  };
  return { said, dismiss: () => setSaid(null), pick, next };
}

export function StarterMenu({ starter }: { starter: Starter }) {
  return <Menu label="Starter plugins" text="Starter plugins" icon="download" align="end" groups={[{ id: "groups", items: STARTER_GROUPS.map(({ id, label }) => ({ id, label })) }]} onPick={starter.pick} />;
}

export function StarterNotice({ starter }: { starter: Starter }) {
  return starter.said ? (
    <Notice tone={starter.said.tone} title={starter.said.title} action={{ label: "Dismiss", onPress: starter.dismiss }}>
      {starter.said.text}
    </Notice>
  ) : null;
}
