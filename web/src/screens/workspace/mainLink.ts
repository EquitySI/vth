import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { run } from "../../api/cli";
import { desktopRemote } from "../../api/devices";
import { isDesktop } from "../../api/desktop";
import { REQUESTED_BY } from "../../api/transport";
import type { IsoTime } from "../../design/contract/common";
import type { IconName, MainChipLink, ToastItem } from "../../design/primitives";
import { formatAgo, formatDate, formatDateTime } from "../shared/format";

// The shell's link to its main (UX-10 W4, UX11-25), for every page at once. The chip in the top bar says which machine
// this is: "This is the main" on the main's own console, "Remote of <main>" on a laptop's browser or a desktop app
// paired with it. One watcher dials the main: while it does not answer the shell says "reconnecting" for 10 s, then
// "offline" as of the last answer, and dials again every 3 s; the page keeps its last copy, drawn grey, and its actions
// are off with the reason. When the main answers again a toast says so, with Refresh. A main that refuses this app's
// version, or that revoked this computer, says so the same way. Nothing on a page is marked stopped because the main
// did not answer.

/** How long a lost link is "reconnecting" before it is "offline". */
export const RECONNECT_MS = 10_000;
/** How often the shell dials again while the main does not answer. */
export const REDIAL_MS = 3_000;
/** How often the shell asks the main while it answers. */
export const CHECK_MS = 10_000;
/** How often the desktop app, the main itself, reads `nodes self` again: each read starts `vth`, and only the count of
 * workers changes. */
const DESKTOP_SELF_MS = 60_000;

export type ShellLinkState = "connected" | "reconnecting" | "offline" | "skew" | "revoked";

/** Which side must update, each side's version and the range the other side takes. */
export interface ShellSkew {
  side: "remote" | "main";
  remote_version: string;
  main_version: string;
  needs: { min: string; max: string };
}

export interface ShellLink {
  state: ShellLinkState;
  main_name: string;
  /** The last answer from the main: what is on screen is as of then. */
  last_contact: IsoTime | null;
  /** When the shell last dialed while the main did not answer. */
  tried_at: IsoTime | null;
  skew: ShellSkew | null;
  revoked_at: IsoTime | null;
}

/** Who looks, for the chip: the main's own console or a remote of it, the main's name and its workers. */
export interface ShellNode {
  role: "main" | "remote";
  main_name: string;
  /** Workers paired to the main, revoked ones not counted; 0 when a remote cannot read them. */
  workers: number;
  link: ShellLink;
}

const MAIN_WORD = "the main";

/** "14:02": the time of day of a moment, for "as of". */
export function clockOf(iso: string): string {
  return formatDateTime(iso).slice(11);
}

/** The sentence starts with a capital when the main has no name yet ("the main"); a machine's name stays as it is. */
function sentence(name: string): string {
  return name.startsWith("the ") ? `The ${name.slice(4)}` : name;
}

/** The chip's word for the link: none while it answers. */
export function linkChip(link: ShellLink): MainChipLink | undefined {
  return link.state === "connected" ? undefined : link.state;
}

/** Why an action is off on every page, said when it is pointed at or focused; null while the main answers. */
export function linkBlocked(link: ShellLink, role: ShellNode["role"]): string | null {
  const name = sentence(link.main_name);
  switch (link.state) {
    case "connected":
      return null;
    case "reconnecting":
    case "offline":
      return role === "remote"
        ? `${name} does not answer: nothing can be started, changed or revoked from this remote until it does.`
        : `${name} does not answer: nothing can be started, changed or revoked until it does.`;
    case "skew":
      return link.skew?.side === "main" ? `Update ${link.main_name} first: its version does not work with this app.` : `Update this app first: ${link.main_name} refuses its version.`;
    case "revoked":
      return "This computer was revoked: pair it again with a new code first.";
  }
}

export interface LinkBannerWords {
  tone: "info" | "warning" | "danger";
  icon: IconName;
  title: string;
  text: string;
  action: "retry" | "pair" | "update" | null;
}

/** The banner at the top of every page while the main does not answer: what is on screen and what can be done. */
export function linkBanner(link: ShellLink, role: ShellNode["role"], now: Date): LinkBannerWords | null {
  const asOf = link.last_contact ? clockOf(link.last_contact) : "never";
  const name = sentence(link.main_name);
  switch (link.state) {
    case "connected":
      return null;
    case "reconnecting":
      return {
        tone: "info",
        icon: "refresh",
        title: `Reconnecting to ${link.main_name}`,
        text: `It stopped answering. You see the last known state as of ${asOf} while this ${role === "remote" ? "remote" : "page"} dials again.`,
        action: null,
      };
    case "offline": {
      const contact = `Last contact ${link.last_contact ? `${asOf}, ${formatAgo(link.last_contact, now)}` : "never"}${link.tried_at ? `; last try ${formatAgo(link.tried_at, now)}` : ""}.`;
      return role === "remote"
        ? {
            tone: "warning",
            icon: "wifiOff",
            title: `${name} does not answer. You see the last known state as of ${asOf}. Nothing you start now will run.`,
            text: `${contact} Runs, jobs, live trading and accounts are on the main: from a remote nothing can be done until it answers. Check that ${link.main_name} is on and on the same network or VPN.`,
            action: "retry",
          }
        : {
            tone: "warning",
            icon: "wifiOff",
            title: `${name} does not answer. You see the last known state as of ${asOf}.`,
            text: `${contact} Jobs on the workers keep running and their results wait there until the main is back: nothing is marked stopped because the main is away. Check that vth is running on this computer.`,
            action: "retry",
          };
    }
    case "skew": {
      const skew = link.skew;
      if (!skew) {
        return null;
      }
      return skew.side === "remote"
        ? {
            tone: "danger",
            icon: "alert",
            title: "Update this side: this computer's app",
            text: `The app runs ${skew.remote_version}; ${link.main_name} runs ${skew.main_version} and accepts remotes ${skew.needs.min} to ${skew.needs.max}. Next: update the app on this computer, then open ${link.main_name} again. Nothing was sent.`,
            action: "update",
          }
        : {
            tone: "danger",
            icon: "alert",
            title: `Update this side: ${link.main_name}, the main`,
            text: `${link.main_name} runs ${skew.main_version}; this app (${skew.remote_version}) works with mains ${skew.needs.min} to ${skew.needs.max}. Next: update ${link.main_name} at its own console. Nothing was sent.`,
            action: null,
          };
    }
    case "revoked":
      return {
        tone: "danger",
        icon: "lock",
        title: `This computer was revoked${link.revoked_at ? ` on ${formatDate(link.revoked_at)}` : ""}. Pair it again with a new code.`,
        text: `${name}'s console revoked it: its streams and the links it made were ended, and the main takes nothing from it. Make a new code at ${link.main_name}'s own console, then pair again.`,
        action: "pair",
      };
  }
}

/** The toast when the main answers again. */
export function linkBackToast(mainName: string, onRefresh: () => void, onDismiss: () => void): ToastItem {
  return {
    id: "main-link-back",
    tone: "info",
    icon: "wifi",
    title: `Connected again to ${mainName}`,
    text: "The pages show current data again. Nothing was sent while it did not answer.",
    actionLabel: "Refresh",
    onAction: onRefresh,
    onDismiss,
  };
}

// -- the watcher ----------------------------------------------------------------------------------------------------

/** Who this window is, as the main says it. */
export interface LinkIdentity {
  role: "main" | "remote";
  main_name: string;
  workers: number;
}

/** One call to the main: it answered (with who looks, when that came with it), it did not answer, or it refused. */
export type DialAnswer =
  | { kind: "answered"; identity?: LinkIdentity | undefined }
  | { kind: "down" }
  | { kind: "skew"; skew: ShellSkew }
  | { kind: "revoked"; revoked_at: IsoTime | null };

export interface LinkSource {
  dial(): Promise<DialAnswer>;
}

/** The link in words from what the watcher knows: the last answer, since when the main is silent and its refusal. */
export function linkOf(mainName: string, seen: LinkSeen, nowMs: number): ShellLink {
  const base = { main_name: mainName, last_contact: seen.last_contact, tried_at: null, skew: null, revoked_at: null };
  if (seen.refused?.kind === "skew") {
    return { ...base, state: "skew", skew: seen.refused.skew };
  }
  if (seen.refused?.kind === "revoked") {
    return { ...base, state: "revoked", revoked_at: seen.refused.revoked_at };
  }
  if (!seen.down) {
    return { ...base, state: "connected" };
  }
  const state = nowMs - seen.down.since_ms < RECONNECT_MS ? "reconnecting" : "offline";
  return { ...base, state, tried_at: seen.down.tried_at };
}

export interface LinkSeen {
  last_contact: IsoTime | null;
  down: { since_ms: number; tried_at: IsoTime } | null;
  refused: Extract<DialAnswer, { kind: "skew" | "revoked" }> | null;
}

const NOTHING_SEEN: LinkSeen = { last_contact: null, down: null, refused: null };

/** A call that never reached the server: fetch fails with a TypeError. A refusal is an answer. */
export function neverReached(error: unknown): boolean {
  return error instanceof TypeError;
}

interface MeAnswer {
  server?: { name?: string };
  error?: { kind?: string; details?: { revoked_at?: string } | null };
}

/** `GET /api/v1/remote/me` on the server that served this page: it answers only `vth serve --remote`, to a paired
 * laptop's cookie, and a revoked one with 401 `DEVICE_REVOKED`. Anything else (the main's own console) is not a remote. */
async function readMe(): Promise<DialAnswer | null> {
  const response = await fetch("/api/v1/remote/me", { credentials: "same-origin", headers: { ...REQUESTED_BY } });
  if (!(response.headers.get("content-type") ?? "").includes("json")) {
    return null;
  }
  const body = (await response.json()) as MeAnswer;
  if (response.status === 401 && body.error?.kind === "DEVICE_REVOKED") {
    return { kind: "revoked", revoked_at: body.error.details?.revoked_at ?? null };
  }
  if (!response.ok || !body.server?.name) {
    return null;
  }
  return { kind: "answered", identity: { role: "remote", main_name: body.server.name, workers: 0 } };
}

/** `vth nodes self` (vt.nodes.self.v1) on the main's own console: its name and its workers. */
async function readSelf(): Promise<DialAnswer> {
  try {
    const self = await run<{ name: string; workers: number }>(["nodes", "self"]);
    return { kind: "answered", identity: { role: "main", main_name: self.name, workers: self.workers } };
  } catch (error) {
    if (neverReached(error)) {
      return { kind: "down" };
    }
    return { kind: "answered" };
  }
}

/** The app's own link: paired with a main, one `/remote/me` call there (pinned to its certificate); else this
 * computer's `vth`, which is the main. */
async function dialDesktop(readLocal: () => Promise<DialAnswer>): Promise<DialAnswer> {
  const { remote, link } = await desktopRemote.check();
  if (!remote.paired) {
    return readLocal();
  }
  const name = remote.main_name ?? remote.url ?? MAIN_WORD;
  if (link.revoked_at) {
    return { kind: "revoked", revoked_at: link.revoked_at };
  }
  if (link.skew) {
    return { kind: "skew", skew: link.skew };
  }
  if (!link.linked && link.last_error?.code === "UNREACHABLE") {
    return { kind: "down" };
  }
  return { kind: "answered", identity: { role: "remote", main_name: name, workers: 0 } };
}

/** The shell's dial in a browser: a laptop paired with the main asks `/remote/me`; the main's console runs `nodes self`.
 * Which one this window is, is settled by the first answer: a remote stays a remote, so a silent main is never taken
 * for the console, and the console does not ask `/remote/me` again. */
export function browserSource(): LinkSource {
  let seat: "remote" | "console" | null = null;
  let selfAt = Number.NEGATIVE_INFINITY;
  const readLocal = async (): Promise<DialAnswer> => {
    if (Date.now() - selfAt < DESKTOP_SELF_MS) {
      return { kind: "answered" };
    }
    const self = await readSelf();
    if (self.kind === "answered" && self.identity) {
      selfAt = Date.now();
    }
    return self;
  };
  return {
    async dial() {
      if (isDesktop()) {
        return dialDesktop(readLocal);
      }
      if (seat === "console") {
        return readSelf();
      }
      let me: DialAnswer | null = null;
      try {
        me = await readMe();
      } catch (error) {
        if (seat === "remote" && neverReached(error)) {
          return { kind: "down" };
        }
      }
      if (me) {
        seat = "remote";
        return me;
      }
      if (seat === "remote") {
        return { kind: "answered" };
      }
      const self = await readSelf();
      if (self.kind === "answered" && self.identity) {
        seat = "console";
      }
      return self;
    },
  };
}

export interface MainLinkWatch {
  /** Null until the first answer says who looks. */
  node: ShellNode | null;
  /** The main answered again after it did not: the "Connected again" toast until it is dismissed. */
  back: boolean;
  dismissBack: () => void;
  /** Dial now (the banner's Retry). */
  retry: () => void;
}

/** The one watcher of the shell's link to its main. It dials every CHECK_MS while the main answers, every REDIAL_MS
 * while it does not, and at once when a read of the shell never reached the server. */
export function useMainLinkWatch(given?: LinkSource): MainLinkWatch {
  // The shell's own source, kept for its life: it remembers whether this window is the console or a remote.
  const [own] = useState(browserSource);
  const source = given ?? own;
  const [identity, setIdentity] = useState<LinkIdentity | null>(null);
  const [seen, setSeen] = useState<LinkSeen>(NOTHING_SEEN);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [back, setBack] = useState(false);
  const [tick, setTick] = useState(0);
  const dialing = useRef(false);
  // The main did not answer, or refused, since its last answer: the next answer says "Connected again".
  const lost = useRef(false);
  const qc = useQueryClient();

  const dial = useEffectEvent(async () => {
    if (dialing.current) {
      return;
    }
    dialing.current = true;
    const answer = await source.dial().catch((error: unknown): DialAnswer => (neverReached(error) ? { kind: "down" } : { kind: "answered" }));
    dialing.current = false;
    const at = Date.now();
    const iso = new Date(at).toISOString();
    setNowMs(at);
    if (answer.kind === "down") {
      lost.current = true;
      setSeen((was) => ({ ...was, down: { since_ms: was.down?.since_ms ?? at, tried_at: iso } }));
    } else if (answer.kind === "answered") {
      if (answer.identity) {
        setIdentity(answer.identity);
      }
      if (lost.current) {
        lost.current = false;
        setBack(true);
      }
      setSeen({ last_contact: iso, down: null, refused: null });
    } else {
      lost.current = true;
      setSeen((was) => ({ ...was, down: null, refused: answer }));
    }
    setTick((count) => count + 1);
  });

  // The first dial, then the next one: soon while the main does not answer, at a calm pace while it does.
  const silent = seen.down !== null;
  useEffect(() => {
    const timer = setTimeout(() => void dial(), tick === 0 ? 0 : silent ? REDIAL_MS : CHECK_MS);
    return () => clearTimeout(timer);
  }, [tick, silent]);

  // A read of the shell that never reached the server: dial now rather than at the next check.
  useEffect(
    () =>
      qc.getQueryCache().subscribe((event) => {
        if (event.type === "updated" && event.action.type === "error" && neverReached(event.action.error)) {
          void dial();
        }
      }),
    [qc],
  );

  const retry = useCallback(() => void dial(), []);
  const dismissBack = useCallback(() => setBack(false), []);
  const name = identity?.main_name ?? MAIN_WORD;
  const link = linkOf(name, seen, Math.max(nowMs, seen.down?.since_ms ?? 0));
  const node = identity ? { role: identity.role, main_name: name, workers: identity.workers, link } : seen.down || seen.refused ? { role: "main" as const, main_name: name, workers: 0, link } : null;
  return { node, back: back && link.state === "connected", dismissBack, retry };
}

