import { useEffect, useEffectEvent, useReducer, useRef, useState, type ReactNode } from "react";
import { jsPluginAddress, reasonOf, type CatalogItem, type CatalogListing, type ChangeAction, type ChangeOffers, type PluginsApi } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";
import { Button, EmptyState, Notice, Screen, Skeleton, Stack, Tabs, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useTicker } from "../devices/useTicker";
import { NowProvider, useNow } from "../shared/clock";
import { toErrorView, useResource } from "../shared/resource";
import { pluginsAddress, type PluginsAddress } from "./address";
import { ChangeDialog } from "./ChangeDialog";
import { changeFlow, changeText, clockText, refusalOf, reviewOf, secondsLeft, type ChangeAddress, type ChangeFlow, type FlowAction, type Job } from "./change";
import { changeLine, familyOf, isClickable, itemsOfTab, offerOf, type Family, type Offer, type PluginsTab } from "./model";
import { PAIR_NOTE, type PairingAction } from "./pairing";
import { PluginList, type PluginListProps } from "./PluginList";

// S-27: Plugins (PLG-15; Spec 41 sections 15 and 16; the PLG-05 and PLG-29 designs). The community catalog in five
// tabs. It reads the catalog and what this machine offers on load and on Refresh. A click on Install, Update, a version,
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
  /** Under the Plugins tab: the installed JS plugins the catalog does not list. */
  others?: ((listed: ReadonlySet<string>) => ReactNode) | undefined;
  /** The catalog page's extras (PLG-30): a cover per row and a press on the title. */
  list?: Pick<PluginListProps, "cover" | "onDetail"> | undefined;
  /** Drawn in place of the tabs: the detail of one item (PLG-30). */
  detail?: ((context: PluginsContext) => ReactNode) | undefined;
  /** Over the list on the All tab: its filters (PLG-30). */
  filter?: ((items: CatalogItem[]) => { items: CatalogItem[]; bar: ReactNode }) | undefined;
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

const PAIRED_KINDS = ["python", "profile", "dataset"] as const;

/** The offers once the page is paired (`paired`) or no longer is: what the server will say on its next read. */
export function withPairing(offers: ChangeOffers, paired: boolean, expiresAt: string | null): ChangeOffers {
  const kinds = { ...offers.kinds };
  for (const family of PAIRED_KINDS) {
    const offer = kinds[family];
    if (paired && offer.changes === "pair") {
      kinds[family] = { changes: "click", reason: null, message: null };
    } else if (!paired && offer.changes === "click") {
      kinds[family] = { changes: "pair", reason: "not_ui_session", message: null };
    }
  }
  return { ...offers, kinds, ui_session: { ...offers.ui_session, paired, expires_at: paired ? expiresAt : null } };
}

interface Ui {
  flow: ChangeFlow | null;
  jobs: Readonly<Record<string, Job>>;
  pinning: string | null;
  problem: ErrorView | null;
  copied: string | null;
}

type UiAction =
  | { type: "flow"; action: FlowAction }
  | { type: "close" }
  | { type: "job"; job: Job }
  | { type: "dismiss-job"; id: string }
  | { type: "pinning"; id: string | null }
  | { type: "problem"; error: ErrorView | null }
  | { type: "copied"; text: string };

const INITIAL: Ui = { flow: null, jobs: {}, pinning: null, problem: null, copied: null };

export function pluginsUi(ui: Ui, action: UiAction): Ui {
  switch (action.type) {
    case "flow":
      return { ...ui, flow: changeFlow(ui.flow, action.action) };
    case "close":
      return { ...ui, flow: null };
    case "job": {
      const flow = ui.flow ? changeFlow(ui.flow, { type: "job", job: action.job }) : null;
      return { ...ui, flow, jobs: { ...ui.jobs, [action.job.request.id]: action.job } };
    }
    case "dismiss-job": {
      const { [action.id]: _gone, ...rest } = ui.jobs;
      return { ...ui, jobs: rest };
    }
    case "pinning":
      return { ...ui, pinning: action.id };
    case "problem":
      return { ...ui, problem: action.error };
    case "copied":
      return { ...ui, copied: action.text };
  }
}

const TABS: { id: PluginsTab; label: string }[] = [
  { id: "all", label: "All" },
  { id: "js", label: "Plugins" },
  { id: "python", label: "Packages" },
  { id: "profile", label: "Profiles" },
  { id: "dataset", label: "Datasets" },
];

const EMPTY_TITLE: Record<PluginsTab, string> = {
  all: "The repository lists no entries",
  js: "The repository lists no plugins",
  python: "The repository lists no packages",
  profile: "The repository lists no profiles",
  dataset: "The repository lists no datasets",
};

const FAMILIES: Record<PluginsTab, readonly Family[]> = {
  all: ["js", "python", "profile", "dataset"],
  js: ["js"],
  python: ["python"],
  profile: ["profile"],
  dataset: ["dataset"],
};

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
  const tab = address.tab;
  const count = (of: PluginsTab) => (catalog.state.data ? { count: itemsOfTab(items, of).filter((item) => item.installed).length } : {});
  return (
    <NowProvider now={clock}>
      <Screen
        title="Plugins"
        large
        aside={
          catalog.state.data || catalog.state.error ? (
            <Button
              variant="secondary"
              icon="refresh"
              label="Refresh"
              busy={catalog.state.stale && !catalog.state.error}
              onPress={() => {
                catalog.refresh();
                offers.refresh();
              }}
            />
          ) : null
        }
      >
        <Tabs label="Plugins" tabs={TABS.map((one) => ({ ...one, ...count(one.id) }))} active={tab} onSelect={(id) => navigate(pluginsAddress({ tab: id as PluginsTab }), { replace: true })}>
          {catalog.state.data === null ? (
            catalog.state.status === "error" && catalog.state.error ? (
              <ErrorNotice title="The plugins did not load" error={catalog.state.error} onRetry={catalog.retry} />
            ) : (
              <Skeleton label="Loading the plugins" shape="table" rows={6} slow={catalog.state.slow} />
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
              onToggleYanked={() => navigate(here({ yanked: !address.yanked }), { replace: true })}
              onOpen={(item) => onOpen(item.id)}
            />
          )}
        </Tabs>
        {dialog}
      </Screen>
    </NowProvider>
  );
}

interface LoadedProps extends PluginsProps {
  listing: CatalogListing;
  ui: Ui;
  context: PluginsContext;
  staleError: ErrorView | null;
  offersError: ErrorView | null;
  onRefresh: () => void;
  onDismissProblem: () => void;
  onToggleYanked: () => void;
  onOpen: (item: CatalogItem) => void;
}

function Loaded(props: LoadedProps) {
  const { listing, ui, context, address } = props;
  const tab = address.tab;
  const all = itemsOfTab(listing.entries, tab);
  const filtered = props.filter && tab === "all" ? props.filter(all) : null;
  const shown = filtered ? filtered.items : all;
  // Why a kind of this tab does not change by click here, or that it asks for a pairing first, said once each above
  // the list.
  const notes = new Map<string, Offer>();
  let paired = false;
  for (const family of FAMILIES[tab]) {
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
      {filtered ? filtered.bar : null}
      {all.length === 0 ? (
        <EmptyState title={EMPTY_TITLE[tab]} icon="puzzle" headingLevel={2}>
          <Text tone="muted">Press Refresh to read the repository again.</Text>
        </EmptyState>
      ) : shown.length === 0 ? null : (
        <PluginList
          label="Plugins"
          items={shown}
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
      {(tab === "js" || tab === "all") && props.others ? props.others(listed) : null}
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
