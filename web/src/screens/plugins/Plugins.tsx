import { useEffect, useEffectEvent, useReducer, useRef, useState, type ReactNode } from "react";
import { jsPluginAddress, reasonOf, type CatalogItem, type CatalogListing, type ChangeAction, type ChangeOffers, type PluginsApi } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";
import { Button, EmptyState, Notice, Screen, Skeleton, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useTicker } from "../devices/useTicker";
import { NowProvider, useNow } from "../shared/clock";
import { toErrorView, useResource } from "../shared/resource";
import { marketAddress, pluginsAddress, type PluginsAddress } from "./address";
import { CreatePlugin } from "./CreatePlugin";
import { MarketBody } from "./Market";
import { INITIAL, pluginsUi, withPairing, type Ui } from "./pageState";
import { ChangeDialog } from "./ChangeDialog";
import { changeText, clockText, refusalOf, reviewOf, secondsLeft, type ChangeAddress, type Job } from "./change";
import { changeLine, familyOf, isClickable, itemsOfTab, offerOf, type Family, type Offer } from "./model";
import { PAIR_NOTE, type PairingAction } from "./pairing";
import { PluginList, type PluginListProps } from "./PluginList";

// S-27: Plugins (PLG-15; Spec 41 sections 15 and 16; the PLG-05, PLG-29 and UX-07e designs). Two pages over one
// catalog: `/plugins` lists the JS plugins only, each with its own tab in the left bar, with the Create a plugin
// section (`?create=1`); `/plugins/marketplace` shows every entry as a card, with its filters. It reads the catalog and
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
  /** Under the list: the installed JS plugins the catalog does not list. */
  others?: ((listed: ReadonlySet<string>) => ReactNode) | undefined;
  /** The list's extras (PLG-30): a cover per row and a press on the title. */
  list?: Pick<PluginListProps, "cover" | "onDetail"> | undefined;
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
  dialog: ReactNode;
}

/** How often a running change is looked at. */
export const JOB_POLL_MS = 1_000;

/** The families each page lists: the JS plugins on the list, everything in the marketplace. */
const FAMILIES: Record<PluginsAddress["page"], readonly Family[]> = {
  list: ["js"],
  market: ["js", "python", "profile", "dataset"],
};

/** The installed JS plugins of a listing, by id. */
const installedJs = (listing: CatalogListing | null): Map<string, string> =>
  new Map((listing?.entries ?? []).filter((item) => item.kind === "js" && item.installed).map((item) => [item.id, item.title]));

export function Plugins(props: PluginsProps) {
  const { api, address, navigate } = props;
  const [ui, dispatch] = useReducer(pluginsUi, INITIAL);
  const clock = useTicker(props.now);
  const catalog = useResource<CatalogListing>((signal) => api.catalog(signal), { now: props.now });
  const offers = useResource<ChangeOffers>((signal) => api.offers(signal), { now: props.now });
  const offersData = offers.state.data;
  const items = catalog.state.data?.entries ?? [];
  const offerFor = (item: CatalogItem): Offer => offerOf(offersData, familyOf(item.kind));
  const itemOf = (id: string) => items.find((item) => item.id === id) ?? null;

  // ---- a read that finds a JS plugin installed elsewhere (a terminal) says so; one this page installed does not ----
  const seen = useRef<Map<string, string> | null>(null);
  const listing = catalog.state.data;
  const compare = useEffectEvent((next: CatalogListing) => {
    const now = installedJs(next);
    const before = seen.current;
    seen.current = now;
    if (before !== null) {
      const arrived = [...now.entries()].filter(([id]) => !before.has(id) && !ui.jobs[id]).map(([, title]) => title);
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
  useEffect(() => {
    if (pairedUntil === null) {
      return undefined;
    }
    const timer = setTimeout(() => ended(), Math.max(0, new Date(pairedUntil).getTime() - Date.parse(props.now())));
    return () => clearTimeout(timer);
  }, [pairedUntil]);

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
        dispatch({ type: "job", job: { ...job, state: next.state, stage: next.stage, error: next.error } });
        if (next.state !== "running") {
          catalog.refresh();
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
          navigate(here({ change: null }), { replace: true });
        }}
        onTick={(need, on) => dispatch({ type: "flow", action: { type: "tick", need, on } })}
        onApply={apply}
        onReviewAgain={() => setAgain((count) => count + 1)}
        onOpen={onOpen}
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
    dialog,
  };
  if (props.detail) {
    return <NowProvider now={clock}>{props.detail(context)}</NowProvider>;
  }
  const market = address.page === "market";
  const loadedAny = catalog.state.data !== null || catalog.state.error !== null;
  const reading = catalog.state.stale && !catalog.state.error;
  const refresh = () => {
    catalog.refresh();
    offers.refresh();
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
      {loadedAny ? (
        <>
          <Button variant="secondary" icon="refresh" label="Refresh" busy={reading && !ui.checking} onPress={refresh} />
          <Button variant="secondary" icon="download" label="Check for updates" busy={reading && ui.checking} onPress={check} />
        </>
      ) : null}
    </Stack>
  );
  const installedCount = itemsOfTab(items, "js").filter((item) => item.installed).length;
  return (
    <NowProvider now={clock}>
      <Screen
        title={market ? "Marketplace" : "Plugins"}
        large
        back={market ? { label: "Plugins", onPress: () => navigate(pluginsAddress()) } : undefined}
        subtitle={catalog.state.data ? (market ? marketLine(items) : installedCount === 0 ? "Nothing is installed yet" : `${installedCount} installed`) : undefined}
        aside={aside}
      >
        <Stack gap={4}>
          {!market && address.create ? (
            <CreatePlugin copied={ui.copied} onCopy={onCopy} onClose={() => navigate(here({ create: false }), { replace: true })} />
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
              listing={catalog.state.data}
              ui={ui}
              context={context}
              staleError={catalog.state.stale ? catalog.state.error : null}
              offersError={offers.state.error}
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

/** "30 entries, 6 installed, 1 update". */
export function marketLine(items: readonly CatalogItem[]): string {
  const held = items.filter((item) => item.installed).length;
  const updates = items.filter((item) => item.update_available && !item.pinned).length;
  return [`${items.length} entries`, `${held} installed`, ...(updates > 0 ? [`${updates} ${updates === 1 ? "update" : "updates"}`] : [])].join(", ");
}

interface LoadedProps extends PluginsProps {
  listing: CatalogListing;
  ui: Ui;
  context: PluginsContext;
  staleError: ErrorView | null;
  offersError: ErrorView | null;
  onRefresh: () => void;
  onDismissProblem: () => void;
  onDismissRefreshed: () => void;
  onToggleYanked: () => void;
  onOpen: (item: CatalogItem) => void;
}

function Loaded(props: LoadedProps) {
  const { listing, ui, context, address } = props;
  const market = address.page === "market";
  const all = market ? listing.entries : itemsOfTab(listing.entries, "js");
  // Why a kind of this tab does not change by click here, or that it asks for a pairing first, said once each above
  // the list.
  const notes = new Map<string, Offer>();
  let paired = false;
  for (const family of FAMILIES[address.page]) {
    if (all.some((item) => familyOf(item.kind) === family)) {
      const offer = offerOf(context.offers, family);
      if (offer.state === "pair") {
        notes.set("pair", offer);
      } else if (offer.state !== "click") {
        notes.set(offer.reason, offer);
      } else if (family !== "js") {
        paired = true;
      }
    }
  }
  const pairedUntil = paired && context.offers?.ui_session?.paired ? context.offers.ui_session.expires_at : null;
  const listed = new Set(listing.entries.map((item) => item.id));
  return (
    <Stack gap={4}>
      {props.staleError ? <ErrorNotice tone="warning" title="The plugins could not be read again" error={props.staleError} onRetry={props.onRefresh} /> : null}
      {listing.reason ? (
        <Notice tone="warning" icon="wifiOff" title="The catalog is the last copy this PC read">
          {listing.reason}
        </Notice>
      ) : null}
      {props.offersError ? <ErrorNotice tone="warning" title="What this PC can change did not load" error={props.offersError} /> : null}
      {ui.problem ? (
        <Notice tone="warning" title="The pin did not change" action={{ label: "Dismiss", onPress: props.onDismissProblem, variant: "secondary" }}>
          {ui.problem.message}
        </Notice>
      ) : null}
      <Stack direction="row" gap={1} wrap align="baseline">
        <Text size="sm" tone="muted">
          Plugins come from the default repository at commit
        </Text>
        <Text size="sm" variant="mono">
          {listing.revision.slice(0, 7)}
        </Text>
        <Text size="sm" tone="muted">
          and a click changes one only after you review it.
        </Text>
      </Stack>
      {pairedUntil !== null ? <PairedNote until={pairedUntil} /> : null}
      {[...notes.values()].map((offer) =>
        offer.state === "pair" ? (
          <Notice key="pair" tone="info" icon="terminal" title="Packages, profiles and datasets ask for a code first">
            {PAIR_NOTE}
          </Notice>
        ) : offer.state === "none" ? (
          <Notice key={offer.reason} tone="warning" icon="lock" title="This page cannot change plugins">
            {offer.reason}
          </Notice>
        ) : offer.state === "command" ? (
          <Notice key={offer.reason} tone="info" icon="terminal" title="Install from a terminal">
            {offer.reason}
          </Notice>
        ) : null,
      )}
      {ui.refreshed.length > 0 ? (
        <Notice tone="success" icon="refresh" title={`Refreshed: ${ui.refreshed.join(", ")} ${ui.refreshed.length === 1 ? "is" : "are"} installed`} action={{ label: "Dismiss", onPress: props.onDismissRefreshed, variant: "secondary" }}>
          {ui.refreshed.length === 1 ? "It was installed outside this page and has its own tab in the left bar." : "They were installed outside this page and have their own tabs in the left bar."}
        </Notice>
      ) : null}
      {all.length === 0 ? (
        <EmptyState title={market ? "The repository lists no entries" : "The repository lists no plugins"} icon="puzzle" headingLevel={2}>
          <Text tone="muted">{market ? "Press Refresh to read the repository again." : "Press Check for updates to read the repository again."}</Text>
        </EmptyState>
      ) : market ? (
        <MarketBody
          items={all}
          address={address}
          context={context}
          navigate={props.navigate}
          onToggleYanked={props.onToggleYanked}
          onOpen={props.onOpen}
        />
      ) : (
        <PluginList
          label="Plugins"
          items={all}
          offerOf={context.offerOf}
          jobs={context.jobs}
          showYanked={address.yanked}
          pinning={context.pinning}
          copied={context.copied}
          cover={props.list?.cover}
          onDetail={props.list?.onDetail}
          onChange={context.onChange}
          onPin={context.onPin}
          onToggleYanked={props.onToggleYanked}
          onOpen={props.onOpen}
          onCopy={context.onCopy}
          onDismissJob={context.onDismissJob}
        />
      )}
      {!market && props.others ? props.others(listed) : null}
    </Stack>
  );
}

/** How long the pairing of this page lasts: the 15 minutes the server granted, counted down. */
function PairedNote({ until }: { until: string }) {
  const now = useNow();
  return (
    <Notice tone="success" icon="link" title="This page is paired with the terminal">
      {`Packages, profiles and datasets change by click. The pairing ends in ${clockText(secondsLeft({ expires_at: until }, now))}, then the page asks for a new code.`}
    </Notice>
  );
}
