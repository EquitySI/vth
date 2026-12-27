import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { BackHandler } from "react-native";
import type { Transport } from "../../api/transport";
import { useConnection } from "../../connection/provider";
import type { ActivityItem } from "../../design/contract/activity";
import { useAlertCounts } from "../../features/alerts/AlertCountsProvider";
import { useOpenAddress } from "../app-shell/AppShell";
import { useBeside } from "../shared/BesideList";
import { OnComputer } from "../shared/OnComputer";
import { useActive } from "../shared/active";
import { nowIso, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { useTap, type Outcome } from "../shared/tap";
import { ActivityDetail } from "./ActivityDetail";
import { ActivityView } from "./ActivityView";
import { ACTIVITY_MS, activityAddress, newestOf, withAllRead, withRead, type ActivityFilter } from "./activity";
import { createActivityClient } from "./client";

// Activity over the paired computer (`/activity`, `?filter=unread|needs`, one item at `?item=<id>`): the list, read again when
// something arrives, on return and every 30 s while it is in front. An item is marked read as it opens.

export interface ActivityAddress {
  filter: ActivityFilter;
  /** The open item. */
  item?: string | undefined;
}

interface Refusal {
  title: string;
  text: string;
}

const refusalOf = (outcome: Exclude<Outcome<unknown>, { is: "done" }>): Refusal => ({ title: outcome.is === "open" ? "Not confirmed" : "It was not marked as read", text: outcome.text });

export function Activity({ address }: { address: ActivityAddress }) {
  return <OnComputer place="activity">{(transport) => <ActivityPlace transport={transport} {...address} />}</OnComputer>;
}

function ActivityPlace({ transport, filter, item }: ActivityAddress & { transport: Transport | null }) {
  const navigate = useOpenAddress();
  const beside = useBeside();
  const active = useActive();
  const { state: link } = useConnection();
  const { counts, refresh: readCounts } = useAlertCounts();
  // The computer the page was opened on, for as long as the page is there.
  const client = useMemo(() => createActivityClient(transport), [transport]);
  const { state, patch, refresh, retry } = useResource((signal) => client.list(signal), { now: nowIso, isEmpty: (list) => list.items.length === 0, ...(active ? { refreshMs: ACTIVITY_MS } : {}) });
  useRefreshOnReturn(active, refresh);
  useRefreshOnLink(link === "connected", refresh);
  const [pages, setPages] = useState(0);
  const [marking, setMarking] = useState(false);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  /** The open item whose read the computer did not take. */
  const [unread, setUnread] = useState<string | null>(null);
  const tap = useTap(refresh);
  const data = state.data;

  // The app polls the newest alert for every screen: another one than before means there is something to read.
  const newest = counts?.newest ?? null;
  const known = useRef(newest);
  useEffect(() => {
    if (known.current !== null && newest !== known.current) {
      refresh();
    }
    known.current = newest;
  }, [newest, refresh]);

  // The first list is what was there; what a later one adds is New.
  const [first, setFirst] = useState<ReadonlySet<string> | null>(null);
  if (data && first === null) {
    setFirst(new Set(data.items.map((entry) => entry.id)));
  }
  const fresh = new Set(first ? (data?.items ?? []).filter((entry) => !first.has(entry.id)).map((entry) => entry.id) : []);

  // What is open stays open when a newer one takes its place in the list.
  const listed = item === undefined ? undefined : data?.items.find((entry) => entry.id === item);
  const [last, setLast] = useState<ActivityItem | null>(null);
  if (listed && listed !== last) {
    setLast(listed);
  }
  const open = listed ?? (last?.id === item ? last : null);

  // Opening one makes it read: the list says so at once, and takes it back when the computer does not take the read.
  const shown = listed && unread !== listed.id ? { ...state, data: data && withRead(data, listed.id, true) } : state;

  const settle = (id: string, outcome: Outcome<void> | null) => {
    if (outcome === null) {
      return;
    }
    if (outcome.is === "done") {
      patch((list) => withRead(list, id, true));
      void readCounts();
    } else if (outcome.is === "refused" && /_NOT_FOUND$/.test(outcome.code)) {
      // A newer one of its kind took its place: nothing to put back.
      refresh();
    } else {
      setUnread(id);
      setRefusal(refusalOf(outcome));
    }
  };
  const markRead = useEffectEvent((id: string) => {
    void tap(`read ${id}`, (request) => client.read(id, request)).then((outcome) => settle(id, outcome));
  });
  // An item is read as it opens, also from its address. Once: a refusal does not ask again until it is opened again.
  const asked = useRef<string | null>(null);
  useEffect(() => {
    if (item === undefined) {
      asked.current = null;
    } else if (listed && asked.current !== listed.id) {
      asked.current = listed.id;
      if (!listed.read) {
        markRead(listed.id);
      }
    }
  }, [item, listed]);

  const readAll = async () => {
    const through = newestOf(data?.items ?? []);
    if (through.length === 0) {
      return;
    }
    setMarking(true);
    setRefusal(null);
    const outcome = await tap("read all", (request) => client.readThrough(through, request));
    if (outcome === null) {
      return;
    }
    setMarking(false);
    if (outcome.is === "done") {
      patch((list) => withAllRead(list, through));
      refresh();
      void readCounts();
    } else {
      setRefusal(refusalOf(outcome));
    }
  };

  const back = () => navigate(activityAddress(filter));
  const goBack = useEffectEvent(back);
  // Android's own Back does what the button in the header does.
  const covers = active && open !== null && !beside;
  useEffect(() => {
    if (!covers) {
      return undefined;
    }
    const pressed = BackHandler.addEventListener("hardwareBackPress", () => {
      goBack();
      return true;
    });
    return () => pressed.remove();
  }, [covers]);

  return (
    <ActivityView
      state={shown}
      filter={filter}
      open={open?.id ?? null}
      detail={open ? <ActivityDetail key={open.id} item={open} refusal={refusal} onBack={beside ? undefined : back} onOpen={navigate} /> : undefined}
      gone={item !== undefined && data !== null && open === null}
      fresh={fresh}
      pages={pages}
      marking={marking}
      refusal={refusal}
      onRetry={data === null ? retry : refresh}
      onFilter={(next) => {
        setPages(0);
        navigate(activityAddress(next));
      }}
      onOpen={(entry) => {
        setRefusal(null);
        setUnread(null);
        navigate(activityAddress(filter, entry.id));
      }}
      onReadAll={readAll}
      onMore={() => setPages((count) => count + 1)}
      onDismiss={() => setRefusal(null)}
    />
  );
}
