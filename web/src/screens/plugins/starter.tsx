import { useEffect, useEffectEvent, useState } from "react";
import { run } from "../../api/cli";
import type { CatalogItem } from "../../api/plugins";
import { Menu, Notice } from "../../design/primitives";
import { isBuiltIn, OFFICIAL_OWNER, spelled, type InstalledRow } from "./model";

// The starter groups of the Plugins page (Spec 37 section 16): one button picks a group, and the review of today opens
// for each of its plugins that is not installed, one after the other. Each review is its own yes; closing one before
// its change ran ends the round. Which plugin is in which group is the list of the core (`plugins list`).

/** A plugin of a starter group, as `vth plugins list` gives it. */
export interface StarterRow {
  plugin: string;
  group: string;
  /** What it is, in one line. */
  line?: string | undefined;
  /** The group `chat` alone: whether the program that the harness starts was found on this PC. */
  program_found?: boolean | undefined;
}

/** The starter group of the chat harnesses. */
export const CHAT_GROUP = "chat";

/** The groups in the order of the core, with their words. */
export const STARTER_GROUPS: readonly { id: string; label: string }[] = [
  { id: "crypto", label: "Crypto" },
  { id: "vietnam", label: "Vietnam" },
  { id: "global", label: "Global markets" },
  { id: "execution", label: "Order execution" },
  { id: CHAT_GROUP, label: "Chat" },
];

/** The plugins that a group installs, by the rule of the core (`--starter <group>`): all of them, but of `chat` the
 * harnesses whose program was found on this PC, or the official ones when none was found. */
export function wantedOf(rows: readonly StarterRow[], group: string): StarterRow[] {
  const all = rows.filter((row) => row.group === group);
  if (group !== CHAT_GROUP) {
    return all;
  }
  const found = all.filter((row) => row.program_found);
  return found.length > 0 ? found : all.filter((row) => spelled(row.plugin).startsWith(`${OFFICIAL_OWNER}.`));
}

/** The harnesses of the group `chat` whose program was found on this PC, by their catalog titles. */
export const foundHarnesses = (rows: readonly StarterRow[], items: readonly CatalogItem[]): string[] =>
  rows.filter((row) => row.group === CHAT_GROUP && row.program_found).map((row) => items.find((item) => spelled(item.id) === spelled(row.plugin))?.title ?? row.plugin);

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
  const wanted = wantedOf(rows, group);
  const found = wanted.flatMap((row) => items.find((item) => spelled(item.id) === spelled(row.plugin)) ?? []);
  return { items: found.filter((item) => !item.installed && !isBuiltIn(item)), unlisted: wanted.length - found.length };
}

/** What the menu says under Chat: which programs were found on this PC. */
export function foundText(found: readonly string[]): string {
  return found.length > 0 ? `Programs found on this PC: ${found.join(", ")}` : "No program of a chat harness was found on this PC";
}

/** Why a pick of the group `chat` has nothing to install: it offers the harnesses of the programs found here, not all. */
const chatIsHere = (found: readonly string[]): string =>
  found.length > 0
    ? "The harness of every program found on this PC is installed. The Marketplace lists the others."
    : "No program of a chat harness was found on this PC, and the official harnesses are installed. The Marketplace lists the others.";

interface Said {
  tone: "info" | "danger";
  title: string;
  text: string;
}

export interface Starter {
  said: Said | null;
  /** The harnesses whose program was found on this PC; null while that is not known. */
  found: string[] | null;
  /** Read which programs were found, before the menu opens. */
  look: () => void;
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
  const [known, setKnown] = useState<StarterRow[] | null>(null);
  const found = known?.some((row) => row.group === CHAT_GROUP) ? foundHarnesses(known, items) : null;
  // A read that fails says nothing here: the pick asks again, and says why it failed.
  const look = () => void read().then(setKnown, () => undefined);
  const pick = (group: string) => {
    setSaid(null);
    return read().then(
        (rows) => {
          setKnown(rows);
          const plan = groupPlan(rows, items, group);
          const [first, ...rest] = plan.items;
          if (!first) {
            setSaid({
              tone: "info",
              title: "Nothing to install in this group",
              text: plan.unlisted > 0 ? "Its other plugins are not in the catalog yet." : group === CHAT_GROUP ? chatIsHere(foundHarnesses(rows, items)) : "All its plugins are here.",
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
    const waiting = worked ? left.flatMap((id) => items.find((item) => item.id === id && !item.installed) ?? []) : [];
    setLeft(waiting.slice(1).map((item) => item.id));
    return waiting[0] ?? null;
  };
  return { said, found, look, dismiss: () => setSaid(null), pick, next };
}

export function StarterMenu({ starter }: { starter: Starter }) {
  const { found } = starter;
  const look = useEffectEvent(() => starter.look());
  useEffect(() => look(), []);
  const items = STARTER_GROUPS.map(({ id, label }) => ({ id, label, detail: id === CHAT_GROUP && found !== null ? foundText(found) : undefined }));
  return <Menu label="Starter plugins" text="Starter plugins" icon="download" align="end" groups={[{ id: "groups", items }]} onPick={starter.pick} />;
}

export function StarterNotice({ starter }: { starter: Starter }) {
  return starter.said ? (
    <Notice tone={starter.said.tone} title={starter.said.title} action={{ label: "Dismiss", onPress: starter.dismiss }}>
      {starter.said.text}
    </Notice>
  ) : null;
}
