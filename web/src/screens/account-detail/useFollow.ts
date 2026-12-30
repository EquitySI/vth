import { useCallback, useEffect, useEffectEvent, useRef, useState, useSyncExternalStore } from "react";
import type { AccountDetailApi, AccountPart } from "../../design/contract/connectors";
import type { ScreenState } from "../../design/contract/common";
import { useResource, type Resource, type ResourceOptions } from "../shared/resource";

// The account page follows the account (Spec 16 section 18.19): a round of quiet reads on a timer, and at once for the
// parts `connectors watch` names. An event only says what to read again; every value on the page is one a command wrote.

/** Every part is read again this often while the page is visible. */
export const ROUND_MS = 60_000;
/** Two rounds start at least this far apart, whatever asks for them. */
export const GAP_MS = 2_000;

const EVERY_PART: readonly AccountPart[] = ["account", "orders"];

// -- one block's quiet read ------------------------------------------------------------------------------------------

export interface Followed<T> extends Resource<T> {
  /** Reads it again and says nothing about it: the data stays until the answer is in, and stays when none comes. */
  reread: () => Promise<void>;
  /** The last quiet read failed: the data shown is the one of `state.fetched_at`. */
  missed: boolean;
}

/** `useResource` with a quiet read beside it. The answer of a quiet read goes in through the resource's own load, so its
 * state has one owner; one that a person's read or a change overtook is dropped, because it is older than what is shown. */
export function useFollowed<T>(load: (signal: AbortSignal) => Promise<T>, options: ResourceOptions<T>): Followed<T> {
  const answered = useRef<{ data: T } | null>(null);
  const resource = useResource((signal) => {
    const answer = answered.current;
    answered.current = null;
    return answer ? Promise.resolve(answer.data) : load(signal);
  }, options);
  const { state, refresh, retry, patch } = resource;
  const [miss, setMiss] = useState<{ of: T | null } | null>(null);
  /** The load and the data of the last render: a round reads them long after the render that started it. */
  const latest = useRef({ load, data: state.data });
  useEffect(() => {
    latest.current = { load, data: state.data };
  });
  /** Counts what a person or the PC changed here: an answer asked for before it is not used. */
  const changes = useRef(0);
  const overtake = useCallback(() => {
    changes.current += 1;
    answered.current = null;
  }, []);

  return {
    state,
    missed: miss !== null && state.fetched_at !== null && miss.of === state.data,
    refresh: useCallback(() => {
      overtake();
      refresh();
    }, [overtake, refresh]),
    retry: useCallback(() => {
      overtake();
      retry();
    }, [overtake, retry]),
    patch: useCallback(
      (update: (data: T) => T) => {
        overtake();
        patch(update);
      },
      [overtake, patch],
    ),
    reread: useCallback(async () => {
      const before = changes.current;
      try {
        const data = await latest.current.load(new AbortController().signal);
        if (changes.current === before) {
          answered.current = { data };
          setMiss(null);
          refresh();
        }
      } catch {
        if (changes.current === before) {
          setMiss({ of: latest.current.data });
        }
      }
    }, [refresh]),
  };
}

/** The time under the title: that of the newest answer, or of the oldest values still shown after a quiet read failed. */
export interface ReadTime {
  at: string;
  missed: boolean;
}

export function readTime(blocks: readonly { state: ScreenState<unknown>; missed: boolean }[]): ReadTime | null {
  const times = (list: typeof blocks) => list.flatMap(({ state }) => (state.fetched_at === null ? [] : [state.fetched_at])).sort();
  const old = times(blocks.filter((block) => block.missed))[0];
  if (old !== undefined) {
    return { at: old, missed: true };
  }
  const newest = times(blocks).at(-1);
  return newest === undefined ? null : { at: newest, missed: false };
}

// -- the rounds ------------------------------------------------------------------------------------------------------

export interface FollowerOptions {
  /** Reads one part again; it settles when the part's answers are in or have failed. */
  read: (part: AccountPart) => Promise<unknown>;
  watch: (onChanged: (parts: AccountPart[]) => void, onEnd: (streams: boolean) => void) => () => void;
}

export interface Follower {
  /** `now`: with a round at once, for a page that was hidden or an account that was not read. */
  start: (now: boolean) => void;
  stop: () => void;
}

/** One round at a time. What is asked for during a round, or within `GAP_MS` of its start, is one round after it. */
export function createFollower({ read, watch }: FollowerOptions): Follower {
  const wanted = new Set<AccountPart>();
  let timer: ReturnType<typeof setInterval> | null = null;
  let leave: (() => void) | null = null;
  let reading = false;
  let resting = false;
  /** False once the connector said it has no stream: it is not asked again. */
  let streams = true;

  const round = () => {
    if (timer === null || reading || resting || wanted.size === 0) {
      return;
    }
    const parts = EVERY_PART.filter((part) => wanted.has(part));
    wanted.clear();
    reading = true;
    resting = true;
    setTimeout(() => {
      resting = false;
      round();
    }, GAP_MS);
    void Promise.allSettled(parts.map(read)).then(() => {
      reading = false;
      round();
    });
  };
  const want = (parts: readonly AccountPart[]) => {
    for (const part of parts) {
      wanted.add(part);
    }
    round();
  };
  const listen = () => {
    if (leave === null && streams) {
      leave = watch(want, (has) => {
        leave = null;
        streams = has;
      });
    }
  };

  return {
    start(now) {
      timer ??= setInterval(() => {
        want(EVERY_PART);
        listen();
      }, ROUND_MS);
      listen();
      if (now) {
        want(EVERY_PART);
      }
    },
    stop() {
      if (timer !== null) {
        clearInterval(timer);
        timer = null;
      }
      wanted.clear();
      leave?.();
      leave = null;
    },
  };
}

function onVisibility(listener: () => void): () => void {
  document.addEventListener("visibilitychange", listener);
  return () => document.removeEventListener("visibilitychange", listener);
}

export interface FollowOptions {
  api: Pick<AccountDetailApi, "watch">;
  accountKey: string;
  /** The account has a session and a connector: only then is it read. Null until the account has answered. */
  readable: boolean | null;
  read: (part: AccountPart) => Promise<unknown>;
}

/** Follows the account on the page while the page is visible and the account can be read. */
export function useFollow({ api, accountKey, readable, read }: FollowOptions): void {
  const visible = useSyncExternalStore(onVisibility, () => document.visibilityState !== "hidden");
  const readPart = useEffectEvent(read);
  const follower = useRef<Follower | null>(null);
  /** The page was hidden or the account could not be read: what it shows may be old. */
  const behind = useRef(false);
  useEffect(() => {
    if (!visible || readable === false) {
      behind.current = true;
    }
    if (!visible || readable !== true) {
      return undefined;
    }
    follower.current ??= createFollower({ read: (part) => readPart(part), watch: (onChanged, onEnd) => api.watch(accountKey, onChanged, onEnd) });
    follower.current.start(behind.current);
    behind.current = false;
    return () => follower.current?.stop();
  }, [visible, readable, api, accountKey]);
}
