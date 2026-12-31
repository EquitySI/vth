import { knownKindOf, type CatalogItem, type CatalogListing, type PluginKind } from "../../api/plugins";
import type { ErrorView } from "../../design/contract/common";
import { CopyCode, EmptyState, Heading, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import { useT } from "../../i18n";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useNow } from "../shared/clock";
import { clockText, secondsLeft } from "./change";
import { marketAddress, NO_FILTERS, pluginsAddress, toggledKinds } from "./address";
import { kindCounts, ofKinds, type InstalledItem } from "./installed";
import { MarketBody } from "./Market";
import { familyOf, KIND_HEADING, NONE_INSTALLED, offeredKinds, offerOf, PAGES_HEADING_KEY, type Family, type Offer } from "./model";
import { checkedOf, GIT_VERSION_COMMAND, newsText } from "./news";
import type { Ui } from "./pageState";
import { PAIR_NOTE } from "./pairing";
import { KindFilter } from "./parts/Badges";
import { PluginList } from "./PluginList";
import { Address } from "./parts/Words";
import type { PluginsContext, PluginsProps } from "./Plugins";

// The Plugins page once the catalog was read (S-27, UX11-20): the notices (a read that failed again, the offline copy,
// what this PC can change, the pairing, a plugin installed elsewhere, a new version), the line that says where the
// plugins come from and when the catalog was checked, and the list under its kind chips or the marketplace.

const FAMILIES: readonly Family[] = ["js", "python", "profile", "dataset", "execution-profile"];

/** "30 entries, 6 installed, 1 update". */
export function marketLine(items: readonly CatalogItem[]): string {
  const held = items.filter((item) => item.installed).length;
  const updates = items.filter((item) => item.update_available && !item.pinned).length;
  return [`${items.length} entries`, `${held} installed`, ...(updates > 0 ? [`${updates} ${updates === 1 ? "update" : "updates"}`] : [])].join(", ");
}

/** The lines of the catalog that this vth left out, because their kind is of a later vth (`left_out`). */
export const leftOutText = (count: number): string =>
  count === 1 ? "1 entry is of a kind that this vth does not know, so it is not listed. An update of vth shows it." : `${count} entries are of a kind that this vth does not know, so they are not listed. An update of vth shows them.`;

export interface LoadedProps extends PluginsProps {
  listing: CatalogListing;
  /** Every plugin this machine has: the rows of the list. */
  held: readonly InstalledItem[];
  /** Why the list may lack a plugin: the pages or `vth plugins list` could not be read. */
  heldError: ErrorView | null;
  /** The list is known to be whole, so an empty one means that nothing is installed. */
  whole: boolean;
  onReadHeld: () => void;
  ui: Ui;
  context: PluginsContext;
  staleError: ErrorView | null;
  offersError: ErrorView | null;
  /** The items a new version came out for while the page was open. */
  news: readonly string[];
  onDismissNews: () => void;
  onRefresh: () => void;
  onDismissProblem: () => void;
  onDismissRefreshed: () => void;
  onToggleYanked: () => void;
  onOpen: (item: CatalogItem) => void;
}

export function Loaded(props: LoadedProps) {
  const { listing, ui, context, address } = props;
  const market = address.page === "market";
  // The marketplace filters its entries by itself.
  const kinds = market ? [] : address.filters.kinds;
  const all: readonly InstalledItem[] = market ? listing.entries : ofKinds(props.held, kinds);
  // Why a kind of this page does not change by click here, or that it asks for a pairing first, said once each above
  // the list.
  const notes = new Map<string, Offer>();
  let paired = false;
  for (const family of FAMILIES) {
    if (context.offers?.local === false || all.some((item) => !item.elsewhere && knownKindOf(item) !== null && familyOf(item.kind) === family)) {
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
  // No git, or one too old: the command that shows which git this PC has, under the reason.
  const js = offerOf(context.offers, "js");
  const gitReason = context.offers?.local && context.offers.kinds.js.reason === "no_git" && js.state === "command" ? js.reason : null;
  const offered = offeredKinds([...listing.entries, ...props.held], kinds);
  const listed = new Set([...listing.entries, ...props.held].map((item) => item.id));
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
      {props.news.length > 0 ? (
        <Notice tone="success" icon="refresh" title="A new version came out" action={{ label: "Dismiss", onPress: props.onDismissNews, variant: "secondary" }}>
          {newsText(props.news, listing)}
        </Notice>
      ) : null}
      <RepoLine listing={listing} />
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
            <Stack gap={2}>
              <Text>{offer.reason}</Text>
              {offer.reason === gitReason ? (
                <CopyCode label="Command that shows the git version" value={GIT_VERSION_COMMAND} copied={context.copied === GIT_VERSION_COMMAND} onCopy={() => context.onCopy(GIT_VERSION_COMMAND)} />
              ) : null}
            </Stack>
          </Notice>
        ) : null,
      )}
      {ui.refreshed.length > 0 ? (
        <Notice tone="success" icon="refresh" title={`Refreshed: ${ui.refreshed.join(", ")} ${ui.refreshed.length === 1 ? "is" : "are"} installed`} action={{ label: "Dismiss", onPress: props.onDismissRefreshed, variant: "secondary" }}>
          {ui.refreshed.length === 1 ? "It was installed outside this page and has its own tab in the left bar." : "They were installed outside this page and have their own tabs in the left bar."}
        </Notice>
      ) : null}
      {!market && props.heldError ? <ErrorNotice tone="warning" title="Some installed plugins could not be read" error={props.heldError} onRetry={props.onReadHeld} /> : null}
      {!market && (props.held.length > 0 || kinds.length > 0) ? (
        <KindFilter
          label="Kind"
          kinds={offered}
          selected={kinds}
          // A number is right only once every part of the list was read.
          counts={props.whole ? kindCounts(props.held) : undefined}
          onToggle={(kind) => props.navigate(pluginsAddress({ ...address, change: null, filters: { ...NO_FILTERS, kinds: toggledKinds(kinds, kind, offered) } }))}
        />
      ) : null}
      {market && listing.left_out ? (
        <Text tone="muted">{leftOutText(listing.left_out)}</Text>
      ) : null}
      {all.length === 0 && market ? (
        <EmptyState title="The repository lists no entries" icon="puzzle" headingLevel={2}>
          <Text tone="muted">Press Refresh to read the repository again.</Text>
        </EmptyState>
      ) : all.length === 0 ? (
        props.whole ? (
          <EmptyState
            title={kinds.length === 0 ? "No plugin is installed" : kinds.length === 1 && kinds[0] ? NONE_INSTALLED[kinds[0]] : "Nothing of these kinds is installed"}
            icon="puzzle"
            headingLevel={2}
            action={{ label: "Open the Marketplace", onPress: () => props.navigate(marketAddress({ filters: { ...NO_FILTERS, kinds } })) }}
          >
            <Text tone="muted">{kinds.length === 0 ? "Plugins that are not installed are in the Marketplace." : "The Marketplace lists what you can install."}</Text>
          </EmptyState>
        ) : props.heldError ? null : (
          <Skeleton label="Loading the plugins" shape="table" rows={6} />
        )
      ) : market ? (
        <MarketBody items={listing.entries} address={address} context={context} fresh={props.news} navigate={props.navigate} onToggleYanked={props.onToggleYanked} onOpen={props.onOpen} />
      ) : (
        <Stack gap={2}>
          {kinds.length === 1 && kinds[0] ? <KindHeading kind={kinds[0]} /> : null}
          <PluginList
            label="Plugins"
            items={[...all]}
            offerOf={context.offerOf}
            jobs={context.jobs}
            broken={context.broken}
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
        </Stack>
      )}
      {!market && props.others && (kinds.length === 0 || kinds.includes("page")) ? props.others(listed) : null}
    </Stack>
  );
}

/** The name of the list of one kind. */
function KindHeading({ kind }: { kind: PluginKind }) {
  const t = useT();
  const pages = t(PAGES_HEADING_KEY);
  return <Heading level={2}>{kind === "page" && pages !== PAGES_HEADING_KEY ? pages : KIND_HEADING[kind]}</Heading>;
}

/** Where the plugins come from, and when the catalog was last checked: "Checked 12 min ago from <repo> at commit
 * <commit>", without the commit when the server names none. */
function RepoLine({ listing }: { listing: CatalogListing }) {
  const checked = checkedOf(listing, useNow());
  return (
    <Stack gap={1}>
      <Stack direction="row" gap={1} wrap align="baseline">
        <Text size="sm" tone="muted">
          Plugins come from the default repository
        </Text>
        {checked.repo === null ? null : (
          <Text size="sm" variant="mono">
            <Address address={checked.repo} />
          </Text>
        )}
        <Text size="sm" tone="muted">
          and a click changes one after you review it.
        </Text>
      </Stack>
      <Stack direction="row" gap={1} wrap align="baseline">
        {checked.when === null ? (
          <Text size="sm" tone="muted">
            Not checked for updates yet.
          </Text>
        ) : (
          <>
            <Text size="sm" tone="muted">{checked.repo === null ? `Checked ${checked.when}` : `Checked ${checked.when} from`}</Text>
            {checked.repo === null ? null : (
              <Text size="sm" variant="mono">
                <Address address={checked.repo} />
              </Text>
            )}
            {checked.commit === null ? null : (
              <>
                <Text size="sm" tone="muted">
                  at commit
                </Text>
                <Text size="sm" variant="mono">
                  {checked.commit}
                </Text>
              </>
            )}
          </>
        )}
      </Stack>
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
