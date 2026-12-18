import { useEffect, useEffectEvent, useState } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { MainLink } from "../../design/contract/workers";
import type { IconName } from "../../design/primitives";
import { formatAgo, formatDateTime } from "../shared/format";
import type { Resource } from "../shared/resource";

// The page's link to its main (UX-10 W4, DIST-08): a read that never reached the main is not an answer, so the page
// keeps the last data it read, says it is as of then, and dials again. Reconnecting for the first 10 s, then offline.
// Nothing on the page is marked stopped or failed because the main did not answer.

/** How long a lost link is "reconnecting" before it is "offline". */
export const RECONNECT_MS = 10_000;
/** How often the page dials again while the main does not answer. */
export const REDIAL_MS = 3_000;

/** A read that failed because the main did not answer, not because it refused. */
export function linkDown(state: ScreenState<unknown>): boolean {
  return state.error?.code === "NETWORK";
}

/** The link in words from what the page knows: when it last read, since when the main is silent, and when it dialed. */
export function linkOf(mainName: string, lastContact: string | null, down: { since_ms: number; tried_at: string } | null, nowMs: number): MainLink {
  if (!down) {
    return { state: "connected", main_name: mainName, last_contact: lastContact, tried_at: null };
  }
  const state = nowMs - down.since_ms < RECONNECT_MS ? "reconnecting" : "offline";
  return { state, main_name: mainName, last_contact: lastContact, tried_at: down.tried_at };
}

export interface LinkBannerWords {
  tone: "info" | "warning";
  icon: IconName;
  title: string;
  text: string;
}

/** The sentence starts with a capital when the main has no name yet ("the main"); a machine's name stays as it is. */
function sentence(name: string): string {
  return name.startsWith("the ") ? `The ${name.slice(4)}` : name;
}

/** "14:02:10": the time of day of a moment, for "as of". */
function clockOf(iso: string): string {
  return formatDateTime(iso).slice(11);
}

/** The banner while the main does not answer: what is on screen and what can be done. Null while it answers. */
export function linkBanner(link: MainLink, now: Date): LinkBannerWords | null {
  const asOf = link.last_contact ? clockOf(link.last_contact) : "never";
  switch (link.state) {
    case "connected":
      return null;
    case "reconnecting":
      return {
        tone: "info",
        icon: "refresh",
        title: `Reconnecting to ${link.main_name}`,
        text: `It stopped answering. You see the last known state as of ${asOf} while this page dials again.`,
      };
    case "offline":
      return {
        tone: "warning",
        icon: "wifiOff",
        title: `${sentence(link.main_name)} does not answer. You see the last known state as of ${asOf}.`,
        text: `Last contact ${link.last_contact ? formatAgo(link.last_contact, now) : "never"}${link.tried_at ? `; last try ${formatAgo(link.tried_at, now)}` : ""}. Jobs on the workers keep running and their results wait there until the main is back: nothing is marked stopped because the main is away.`,
      };
  }
}

/** Watches a screen's reads: remembers when the main went silent, dials again every REDIAL_MS and says the link's state. */
export function useMainLink<T>(resource: Resource<T>, mainName: string, now: () => string): MainLink {
  const { state } = resource;
  const [down, setDown] = useState<{ since_ms: number; tried_at: string } | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const failed = linkDown(state);
  const answered = state.error === null && !state.stale && state.status !== "loading";
  if (failed && !down) {
    setDown({ since_ms: Date.now(), tried_at: now() });
  } else if (answered && down) {
    setDown(null);
  }

  const redial = useEffectEvent(() => {
    setNowMs(Date.now());
    setDown((was) => (was ? { ...was, tried_at: now() } : was));
    if (state.data !== null) {
      resource.refresh();
    } else {
      resource.retry();
    }
  });
  useEffect(() => {
    if (!down || !failed) {
      return undefined;
    }
    const timer = setTimeout(redial, REDIAL_MS);
    return () => clearTimeout(timer);
  }, [down, failed]);

  return linkOf(mainName, state.fetched_at, down, down ? Math.max(nowMs, down.since_ms) : nowMs);
}
