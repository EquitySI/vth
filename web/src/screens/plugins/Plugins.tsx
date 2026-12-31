import { useEffect, useEffectEvent, useReducer, useRef, useState, type ReactNode } from "react";
import { jsPluginAddress, reasonOf, type CatalogItem, type CatalogListing, type ChangeAction, type ChangeOffers, type JsPluginItem, type PluginsApi } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";
import { shownName } from "../../design/contract/pluginIds";
import { Button, Screen, Skeleton, Stack } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useTicker } from "../devices/useTicker";
import { NowProvider } from "../shared/clock";
import { toErrorView, useResource } from "../shared/resource";
import { marketAddress, NO_FILTERS, pluginsAddress, type PluginsAddress } from "./address";
import { CreatePlugin } from "./CreatePlugin";
import { Loaded, marketLine } from "./Loaded";
import { INITIAL, pluginsUi, withPairing } from "./pageState";
import { ChangeDialog } from "./ChangeDialog";
import { changeText, refusalOf, reviewOf, type ChangeAddress, type Job } from "./change";
import { brokenItems, installedCount, installedItems } from "./installed";
import { changeLine, familyOf, isClickable, itemOffer, type InstalledRow, type Offer } from "./model";
import { latestOf, needsRestart, newVersions, NEWS_POLL_MS } from "./news";
import { type PairingAction } from "./pairing";
import { type PluginListProps } from "./PluginList";
import { markIncluded, readIncluded, readInstalled, readStarters, useIncluded, StarterMenu, StarterNotice, useStarter, type StarterRow } from "./starter";

// S-27: Plugins (PLG-15; Spec 41 sections 15 and 16; the PLG-05, PLG-29 and UX-07e designs). Two pages over one
// catalog: `/plugins` lists every installed plugin of every kind (`installed.ts`), or only those of `?kind=`, with the
// Create a plugin section (`?create=1`); `/plugins/marketplace` shows every entry as a card, with its filters. It reads the catalog and
// what this machine offers on load, on Refresh and on Check for updates; nothing polls but a change that runs. A click on Install, Update, a version,
// or Remove only changes the address; the address opens the review, which `prepare` reads and only its main button
// applies. A change that runs is looked at once a second until it ends. A package, a profile or a dataset needs a page
// the person paired (PLG-45): the first click opens the pairing box, which asks the server for a code on its terminal,
// and the same modal goes on to the review once the code was right; the pairing lasts 15 minutes. A kind that does not
// change by click here shows its command and says why; a page that is not this PC's own shows no change control. The
// PC only: a phone or a tablet never reaches this page.

export interface PluginsProps {
  api: PluginsApi;
  /** The clock, as an ISO time. */
  now: () => string;
  copy: (text: string) => void;
  address: PluginsAddress;
  navigate: (address: string, options?: { replace?: boolean }) => void;
  /** A change ended: what else lists plugins (the sidebar) reads again. */
  onChanged?: (() => void) | undefined;
  /** Under the list: what the list does not hold, given the ids it does. */
  others?: ((listed: ReadonlySet<string>) => ReactNode) | undefined;
  /** The list's extras (PLG-30): a cover per row and a press on the title. */
  list?: Pick<PluginListProps, "cover" | "onDetail"> | undefined;
  /** Which plugin is in which starter group; `vth plugins list` unless a test gives it. */
  starters?: (() => Promise<StarterRow[]>) | undefined;
  /** What came with the desktop app; `vth plugins list` unless a test gives it. Read in the desktop app only. */
  included?: (() => Promise<string[]>) | undefined;
  /** Every package, profile and dataset installed here; `vth plugins list` unless a test gives it. */
  installed?: (() => Promise<InstalledRow[]>) | undefined;
  /** Drawn in place of the page: the detail of one item (PLG-30). */
  detail?: ((context: PluginsContext) => ReactNode) | undefined;
}

/** What the detail page shares with the list. */
export interface PluginsContext {
  catalog: CatalogListing | null;
  offers: ChangeOffers | null;
  offerOf: (item: CatalogItem) => Offer;
  jobs: Readonly<Record<string, Job>>;
  pinning: string | null;
  copied: string | null;
  onChange: (action: ChangeAction, item: CatalogItem, version: string | null) => void;
  onPin: (item: CatalogItem, pinned: boolean) => void;
  onCopy: (text: string) => void;
  onDismissJob: (id: string) => void;
  /** The installed plugins that do not load, by id, with why. */
  broken: ReadonlyMap<string, string | null>;
  dialog: ReactNode;
  /** How the catalog's own read stands, for a detail opened before it came. */
  reading: { error: ErrorView | null; slow: boolean; retry: () => void };
}

/** The longest a timer waits: a delay past 32 bits fires at once. */
export const MAX_TIMER_MS = 2 ** 31 - 1;

/** How often a running change is looked at. */
export const JOB_POLL_MS = 1_000;

/** The shown names of the installed JS plugins of a listing, by id. */
const installedJs = (listing: CatalogListing | null): Map<string, string> =>
  new Map((listing?.entries ?? []).filter((item) => item.kind === "js" && item.installed).map((item) => [item.id, shownName(item.id, item.tier)]));

export function Plugins(props: PluginsProps) {
  const { api, address, navigate } = props;
  const [ui, dispatch] = useReducer(pluginsUi, INITIAL);
  const clock = useTicker(props.now);
  const catalog = useResource<CatalogListing>((signal) => api.catalog(signal), { now: props.now });
  const offers = useResource<ChangeOffers>((signal) => api.offers(signal), { now: props.now });
  const offersData = offers.state.data;
  // The JS plugins of this PC as the host reads them: one that does not load says so in its row.
  const hosted = useResource<JsPluginItem[]>(() => api.installedJs(), { now: props.now });
  // The packages, profiles and datasets of this PC: the catalog does not have them all.
  const held = useResource<InstalledRow[]>(() => (props.installed ?? readInstalled)(), { now: props.now });
  const fromApp = useIncluded(offersData?.install_mode === "frozen_sidecar", props.included ?? readIncluded);
  const items = markIncluded(catalog.state.data?.entries ?? [], fromApp);
  const broken = brokenItems(items, hosted.state.data ?? [], held.state.data ?? []);
  const offerFor = (item: CatalogItem): Offer => itemOffer(offersData, item);
  const itemOf = (id: string) => items.find((item) => item.id === id) ?? null;

  // ---- a read that finds a JS plugin installed elsewhere (a terminal) says so; one this page installed does not ----
  const seen = useRef<Map<string, string> | null>(null);
  const latest = useRef<Map<string, string> | null>(null);
  const [news, setNews] = useState<string[]>([]);
  const listing = catalog.state.data;
  const compare = useEffectEvent((next: CatalogListing) => {
    const now = installedJs(next);
    const before = seen.current;
    seen.current = now;
    // A version that came out since the last read: the page says so until it is dismissed.
    const came = latest.current === null ? [] : newVersions(latest.current, next);
    latest.current = latestOf(next);
    if (came.length > 0) {
      setNews((shown) => [...shown, ...came.filter((id) => !shown.includes(id))]);
    }
    if (before !== null) {
      const arrived = [...now.entries()].filter(([id]) => !before.has(id) && !ui.jobs[id]).map(([, name]) => name);
      if (arrived.length > 0) {
        dispatch({ type: "refreshed", titles: arrived });
      }
    }
  });
  useEffect(() => {
    if (listing) {
      compare(listing);
    }
  }, [listing]);
  // The catalog is read again every few minutes, to find a new version while the page is open.
  const poll = useEffectEvent(() => catalog.refresh());
  useEffect(() => {
    const timer = setInterval(() => poll(), NEWS_POLL_MS);
    return () => clearInterval(timer);
  }, []);
  const stale = catalog.state.stale;
  useEffect(() => {
    if (!stale) {
      dispatch({ type: "checking", on: false });
    }
  }, [stale]);

  // ---- the modal: the address names a change, and a flow reads it ----
  const [again, setAgain] = useState(0);
  const change = address.change;
  const target = change ? itemOf(change.id) : null;
  // Only a kind that changes by click here (after a pairing, for `pair`) opens the modal: any other address opens nothing.
  const clickable = target !== null && isClickable(offerFor(target));
  const ready = catalog.state.data !== null && offers.state.data !== null;
  const key = change && clickable ? `${changeText(change)}#${again}` : null;
  // ---- pairing: the code is on the server's terminal, never in an answer; the page keeps none of what was typed ----
  const pairing = (flowKey: string, action: PairingAction) => dispatch({ type: "flow", action: { type: "pairing", key: flowKey, action } });
  const unpaired = (error: unknown): boolean => {
    const view = toErrorView(error);
    return view.code === "FORBIDDEN" && reasonOf(view) === "not_ui_session";
  };
  /** A pairing that ended (15 minutes, a restart): the page asks for a code again. */
  const forgetPairing = () => {
    offers.patch((data) => withPairing(data, false, null));
    offers.refresh();
  };
  const askCode = (flowKey: string) => {
    pairing(flowKey, { type: "ask" });
    api.pair().then(
      (answer) => pairing(flowKey, { type: "offered", expires_at: answer.expires_at }),
      (error: unknown) => pairing(flowKey, { type: "refused", error: toErrorView(error) }),
    );
  };
  const confirmCode = (code: string) => {
    const flowKey = ui.flow?.key;
    if (flowKey === undefined || ui.flow?.phase.step !== "pairing") {
      return;
    }
    pairing(flowKey, { type: "check" });
    api.confirm(code).then(
      (answer) => {
        // Paired: the same modal goes on to the review of the change.
        offers.patch((data) => withPairing(data, true, answer.expires_at));
        offers.refresh();
        setAgain((count) => count + 1);
      },
      (error: unknown) => pairing(flowKey, { type: "refused", error: toErrorView(error) }),
    );
  };
  // `session/pair` is sent once per flow, even when an effect runs twice: each one writes a code on the terminal.
  const asked = useRef<string | null>(null);

  const reviewing = useEffectEvent((signal: AbortSignal, wanted: ChangeAddress, flowKey: string) => {
    if (target === null) {
      return;
    }
    const family = familyOf(target.kind);
    if (offerFor(target).state === "pair") {
      dispatch({ type: "flow", action: { type: "pair", key: flowKey } });
      if (asked.current !== flowKey) {
        asked.current = flowKey;
        askCode(flowKey);
      }
      return;
    }
    dispatch({ type: "flow", action: { type: "start", key: flowKey } });
    const yanked = target.versions.some((row) => row.version === wanted.version && row.yanked);
    const slow = setTimeout(() => dispatch({ type: "flow", action: { type: "slow" } }), 10_000);
    api
      .prepare(
        {
          kind: family,
          action: wanted.action,
          name: wanted.id,
          ...(wanted.version === null ? {} : { version: wanted.version }),
          ...(yanked ? { allow_yanked: true } : {}),
        },
        signal,
      )
      .then(
        (prepared) => dispatch({ type: "flow", action: { type: "prepared", review: reviewOf(prepared, wanted.action, wanted.id) } }),
        (error: unknown) => {
          if (signal.aborted) {
            return;
          }
          if (family !== "js" && unpaired(error)) {
            // The pairing ended since the offers were read: pair again in the same modal.
            forgetPairing();
            dispatch({ type: "flow", action: { type: "pair", key: flowKey } });
            askCode(flowKey);
            return;
          }
          dispatch({ type: "flow", action: { type: "failed", error: toErrorView(error) } });
        },
      )
      .finally(() => clearTimeout(slow));
  });
  useEffect(() => {
    if (key === null || change === null) {
      asked.current = null;
      dispatch({ type: "close" });
      return undefined;
    }
    if (!ready) {
      return undefined;
    }
    const controller = new AbortController();
    reviewing(controller.signal, change, key);
    return () => controller.abort();
  }, [key, ready]);

  // ---- the end of the 15 minutes: the server forgets the pairing, and so does the page ----
  const pairedUntil = offersData?.ui_session?.paired ? offersData.ui_session.expires_at : null;
  const ended = useEffectEvent(() => forgetPairing());
  // An end further away than one timer can wait is waited for in rounds.
  const [round, setRound] = useState(0);
  useEffect(() => {
    if (pairedUntil === null) {
      return undefined;
    }
    const left = Math.max(0, new Date(pairedUntil).getTime() - Date.parse(props.now()));
    const timer = setTimeout(() => (left > MAX_TIMER_MS ? setRound((count) => count + 1) : ended()), Math.min(left, MAX_TIMER_MS));
    return () => clearTimeout(timer);
  }, [pairedUntil, round]);

  const apply = () => {
    const phase = ui.flow?.phase;
    if (phase?.step !== "review" || change === null) {
      return;
    }
    dispatch({ type: "flow", action: { type: "apply" } });
    api.apply(phase.review.confirm_id).then(
      ({ job_id }) => {
        const job: Job = { id: job_id, kind: target ? familyOf(target.kind) : "js", request: change, state: "running", stage: null, error: null };
        dispatch({ type: "flow", action: { type: "applied", job } });
        dispatch({ type: "job", job });
      },
      (error: unknown) => {
        const view = toErrorView(error);
        const refusal = refusalOf(view);
        if (refusal?.kind === "unpaired") {
          forgetPairing();
        }
        dispatch({ type: "flow", action: refusal ? { type: "refused", refusal } : { type: "failed", error: view } });
      },
    );
  };

  // ---- a running change is looked at once a second; a finished one is read into the list ----
  const running = Object.values(ui.jobs).filter((job) => job.state === "running");
  const look = useEffectEvent(async () => {
    for (const job of Object.values(ui.jobs).filter((candidate) => candidate.state === "running")) {
      try {
        const next = await api.job(job.id);
        dispatch({
          type: "job",
          job: { ...job, state: next.state, stage: next.stage, error: next.error, percent: next.percent ?? job.percent, log: next.log ?? job.log, download: next.download ?? job.download, restart: needsRestart(next) },
        });
        if (next.state !== "running") {
          catalog.refresh();
          hosted.refresh();
          held.refresh();
          props.onChanged?.();
        }
      } catch {
        // The next look asks again.
      }
    }
  });
  const runningKey = running.map((job) => job.id).join(",");
  useEffect(() => {
    if (runningKey === "") {
      return undefined;
    }
    const timer = setInterval(() => void look(), JOB_POLL_MS);
    return () => clearInterval(timer);
  }, [runningKey]);

  // ---- the page ----
  const here = (rest: Partial<PluginsAddress> = {}) => pluginsAddress({ ...address, ...rest });
  const onChange = (action: ChangeAction, item: CatalogItem, version: string | null) =>
    navigate(here({ change: { action, id: item.id, version: action === "remove" ? null : version } }));
  const starter = useStarter({
    items,
    read: props.starters ?? readStarters,
    clickable: (item) => isClickable(offerFor(item)),
    open: (item) => onChange("install", item, item.latest),
  });
  const onPin = (item: CatalogItem, pinned: boolean) => {
    dispatch({ type: "pinning", id: item.id });
    dispatch({ type: "problem", error: null });
    api.pin(item.id, pinned ? item.current : null, familyOf(item.kind)).then(
      (answer) => {
        catalog.patch((data) => ({ ...data, entries: data.entries.map((row) => (row.id === item.id ? { ...row, pinned: answer.pinned } : row)) }));
        catalog.refresh();
        dispatch({ type: "pinning", id: null });
      },
      (error: unknown) => {
        dispatch({ type: "pinning", id: null });
        dispatch({ type: "problem", error: toErrorView(error) });
      },
    );
  };
  const onCopy = (text: string) => {
    props.copy(text);
    dispatch({ type: "copied", text });
  };
  const onDismissJob = (id: string) => dispatch({ type: "dismiss-job", id });
  /** Stop the modal's job: it stops at its next stage, or it is too late once it installs. */
  const onCancelJob = () => {
    const phase = ui.flow?.phase;
    if (phase?.step !== "job" || phase.job.state !== "running") {
      return;
    }
    const id = phase.job.request.id;
    dispatch({ type: "job-cancel", id, cancel: "requested" });
    api.cancel(phase.job.id).then(
      () => undefined,
      // `too_late`: it is installing. `job_done`: it ended first, and the next look reads how.
      (error: unknown) => dispatch({ type: "job-cancel", id, cancel: reasonOf(toErrorView(error)) === "too_late" ? "too_late" : "open" }),
    );
  };
  const onOpen = (id: string) => navigate(jsPluginAddress(id));
  const dialog =
    ui.flow && change && target ? (
      <ChangeDialog
        flow={ui.flow}
        address={change}
        current={target.current}
        tier={target.tier}
        onClose={() => {
          // A change the person watched to its end needs no strip in its row; one still running keeps it.
          const phase = ui.flow?.phase;
          if (phase?.step === "job" && phase.job.state !== "running") {
            dispatch({ type: "dismiss-job", id: phase.job.request.id });
          }
          // A server that could not show a code: the rows fall back to the command line, with the reason.
          if (phase?.step === "pairing" && phase.pairing.state === "no_terminal") {
            offers.refresh();
          }
          dispatch({ type: "close" });
          const following = starter.next(phase?.step === "job" && phase.job.state === "succeeded");
          navigate(here({ change: following ? { action: "install", id: following.id, version: following.latest } : null }), { replace: true });
        }}
        onTick={(need, on) => dispatch({ type: "flow", action: { type: "tick", need, on } })}
        onApply={apply}
        onReviewAgain={() => setAgain((count) => count + 1)}
        cli={changeLine(target, change)}
        copied={ui.copied}
        onCopy={onCopy}
        onConfirmCode={confirmCode}
        onAskCode={() => {
          if (ui.flow) {
            askCode(ui.flow.key);
          }
        }}
        pairedUntil={familyOf(target.kind) === "js" ? null : pairedUntil}
        item={target}
        onGo={(to) => navigate(to)}
        onCancelJob={onCancelJob}
      />
    ) : null;
  const context: PluginsContext = {
    catalog: catalog.state.data,
    offers: offersData,
    offerOf: offerFor,
    jobs: ui.jobs,
    pinning: ui.pinning,
    copied: ui.copied,
    onChange,
    onPin,
    onCopy,
    onDismissJob,
    broken,
    dialog,
    reading: { error: catalog.state.error, slow: catalog.state.slow, retry: catalog.retry },
  };
  // ---- with nothing installed the marketplace is where Plugins opens ----
  // Only the plain address: the kinds a person asked for, a detail, a change, the withdrawn versions or the Create section
  // stay where they were asked for, and so does a change that runs, or that ended and was not dismissed (Done dismisses
  // it). A list that is read again still has the numbers of before the change: only a settled one says that nothing is installed.
  const count = installedCount(listing?.entries ?? null, hosted.state.data, held.state.data);
  const plain = address.page === "list" && address.filters.kinds.length === 0 && !address.create && !address.yanked && change === null && address.item === null && Object.keys(ui.jobs).length === 0;
  const empty = count === 0 && !catalog.state.stale && !hosted.state.stale && !held.state.stale;
  const leave = useEffectEvent(() => navigate(marketAddress(), { replace: true }));
  useEffect(() => {
    if (plain && empty) {
      leave();
    }
  }, [plain, empty]);
  if (props.detail) {
    return <NowProvider now={clock}>{props.detail(context)}</NowProvider>;
  }
  const market = address.page === "market";
  const loadedAny = catalog.state.data !== null || catalog.state.error !== null;
  const reading = catalog.state.stale && !catalog.state.error;
  const refresh = () => {
    catalog.refresh();
    offers.refresh();
    hosted.refresh();
    held.refresh();
  };
  const check = () => {
    dispatch({ type: "checking", on: true });
    catalog.refresh();
  };
  const aside = market ? (
    loadedAny ? <Button variant="secondary" icon="refresh" label="Refresh" busy={reading} onPress={refresh} /> : null
  ) : (
    <Stack direction="row" gap={2} align="center" wrap>
      <Button variant="secondary" icon="puzzle" label="Marketplace" onPress={() => navigate(marketAddress())} />
      <Button variant="secondary" icon="plus" label="New plugin" pressed={address.create} onPress={() => navigate(here({ create: !address.create }), { replace: true })} />
      {catalog.state.data && offersData?.local ? <StarterMenu starter={starter} /> : null}
      {loadedAny ? (
        <>
          <Button variant="secondary" icon="refresh" label="Refresh" busy={reading && !ui.checking} onPress={refresh} />
          <Button variant="secondary" icon="download" label="Check for updates" busy={reading && ui.checking} onPress={check} />
        </>
      ) : null}
    </Stack>
  );
  const createKind = (address.filters.kinds.length === 1 ? address.filters.kinds[0] : null) ?? "page";
  const countLine = count === null ? undefined : count === 0 ? "Nothing is installed yet" : `${count} installed`;
  return (
    <NowProvider now={clock}>
      <Screen
        title={market ? "Marketplace" : "Plugins"}
        large
        back={market ? { label: "Plugins", onPress: () => navigate(pluginsAddress()) } : undefined}
        subtitle={catalog.state.data ? (market ? marketLine(items) : countLine) : undefined}
        aside={aside}
      >
        <Stack gap={4}>
          {market ? null : <StarterNotice starter={starter} />}
          {!market && address.create ? (
            <CreatePlugin
              kind={createKind}
              onKind={(kind) => navigate(here({ filters: { ...NO_FILTERS, kinds: [kind] } }), { replace: true })}
              copied={ui.copied}
              onCopy={onCopy}
              onClose={() => navigate(here({ create: false }), { replace: true })}
            />
          ) : null}
          {catalog.state.data === null ? (
            catalog.state.status === "error" && catalog.state.error ? (
              <ErrorNotice title={market ? "The marketplace did not load" : "The plugins did not load"} error={catalog.state.error} onRetry={catalog.retry} />
            ) : (
              <Skeleton label={market ? "Loading the marketplace" : "Loading the plugins"} shape={market ? "cards" : "table"} rows={6} slow={catalog.state.slow} />
            )
          ) : (
            <Loaded
              {...props}
              listing={{ ...catalog.state.data, entries: items }}
              held={installedItems(items, hosted.state.data, held.state.data, new Set(Object.keys(ui.jobs)))}
              heldError={hosted.state.error ?? held.state.error}
              whole={count !== null}
              onReadHeld={() => {
                hosted.refresh();
                held.refresh();
              }}
              ui={ui}
              context={context}
              staleError={catalog.state.stale ? catalog.state.error : null}
              offersError={offers.state.error}
              news={news}
              onDismissNews={() => setNews([])}
              onRefresh={catalog.refresh}
              onDismissProblem={() => dispatch({ type: "problem", error: null })}
              onDismissRefreshed={() => dispatch({ type: "refreshed", titles: [] })}
              onToggleYanked={() => navigate(here({ yanked: !address.yanked }), { replace: true })}
              onOpen={(item) => onOpen(item.id)}
            />
          )}
        </Stack>
        {dialog}
      </Screen>
    </NowProvider>
  );
}
