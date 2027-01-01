import { useMemo, useState } from "react";
import { assetParts } from "../../api/plugins-desktop";
import { knownKindOf, pluginKindOf, type CatalogItem, type CatalogVersion, type PluginsApi } from "../../api/plugins";
import type { ProfileSource } from "../../api/profiles";
import type { ProfileRow } from "../../design/contract/profiles";
import { shownName } from "../../design/contract/pluginIds";
import { Badge, Button, Card, Columns, EmptyState, Heading, Icon, KeyValue, Notice, ProgressBar, Screen, Select, Skeleton, Stack, Table, Text, type Column, type IconName } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { formatDate } from "../shared/format";
import { useResource } from "../shared/resource";
import { ChangeLog } from "./ChangeLog";
import { stripText, type Job } from "./change";
import { ExecutionRules } from "./ExecutionRules";
import { entryLines, InstallMethod } from "./InstallMethod";
import type { PluginsAddress } from "./address";
import { CardActions } from "./Market";
import { actionFor, compareVersions, hasYanked, INSTALL_WITHDRAWN, isClickable, isWithdrawn, newestFirst, NO_TERMINAL, ownerOf, releasedAt, shortCommit, slugOf, statusOf, UNKNOWN_KIND, versionChoices, type ItemStatus, type Offer, type VersionChoice } from "./model";
import { Needs } from "./Needs";
import { addedTo, addsText } from "./news";
import { PAIR_FIRST } from "./pairing";
import type { PluginsContext } from "./Plugins";
import { KindChip, OwnerBadge, WithdrawnBadge } from "./parts/Badges";
import { Cover, EntryTile, ShotViewer, type ShotItem } from "./parts/Pictures";
import { parseReadme } from "./parts/readme";
import { placedPictures, Readme } from "./parts/Readme";
import { ExtLink } from "./parts/Words";
import { Strip } from "./PluginList";
import { Recipe } from "./Recipe";

// The detail of one catalog item (PLG-30, the PLG-29 design; `/plugins?item=<id>&version=<v>`). The heading is the
// shown name with the author's title under it. The left column says what it is: the owner's badge, the kind, how it stands
// and the summary; the README of the version shown, with its pictures in place (FINAL-5112); the cover and the screenshots
// the README does not place itself, or the tile of an entry without a picture; a profile's fields; how it is installed, as the command the click runs and the same
// thing by hand; the downloads of a dataset recipe; the changelog by version, and what the version shown needs. The right column is the install card (one primary action
// by state and the version) and the facts. A kind that does not change by click here says why and keeps its command;
// nothing is a dead button. Opened from the marketplace the same page is one level (the UX-06 design): the button split
// from its version menu in the header, the versions in a short table, and beside them what it adds to the app.

const BACK = "Back to the list";

export interface DetailProps {
  context: PluginsContext;
  /** `profiles` reads the fields of an installed profile; left out, a profile's detail says where to see them. */
  api: Pick<PluginsApi, "entry"> & Partial<Pick<PluginsApi, "profiles">>;
  id: string;
  /** The version the address names; null: the latest. */
  version: string | null;
  now: () => string;
  onBack: () => void;
  onVersion: (version: string) => void;
  /** Opened from the marketplace: its address and where a press goes. Left out: the detail of the list. */
  market?: MarketPlace | undefined;
}

export interface MarketPlace {
  address: PluginsAddress;
  navigate: (address: string, options?: { replace?: boolean }) => void;
  onToggleYanked: () => void;
  onOpen: (item: CatalogItem) => void;
}

/** The version the page shows: the address's, else the latest. One the item does not have shows the latest and says so. */
export function chosenOf(item: CatalogItem, requested: string | null): { row: CatalogVersion; missing: string | null } | null {
  const asked = requested === null ? null : (item.versions.find((row) => row.version === requested) ?? null);
  const row = asked ?? item.versions.find((candidate) => candidate.version === item.latest) ?? item.versions[0] ?? null;
  return row ? { row, missing: requested !== null && asked === null ? requested : null } : null;
}

/** The version dropdown: newest first, a withdrawn one only when it is the one shown, the one installed or the one an install
 * takes. */
export function versionOptions(item: CatalogItem, chosen: string) {
  return newestFirst(item.versions)
    .filter((row) => !row.yanked || row.version === chosen || row.version === item.current || row.version === item.latest)
    .map((row) => {
      const marks = [row.version === item.latest ? "Latest" : null, row.version === item.current ? "Installed" : null].filter((mark): mark is string => mark !== null);
      return { value: row.version, label: row.version, hint: row.yanked ? "Withdrawn" : marks.length === 2 ? "Latest, installed" : marks[0] };
    });
}

const LABEL = { install: "Install", update: "Update to", use: "Use", remove: "Remove" } as const;

export function Detail(props: DetailProps) {
  const { context, id } = props;
  const label = props.market ? "Marketplace" : BACK;
  const back = { label, onPress: props.onBack };
  if (context.catalog === null) {
    const { error, slow, retry } = context.reading;
    return (
      <Screen title="Plugin" back={back}>
        {error ? <ErrorNotice title="The entry did not load" error={error} onRetry={retry} /> : <Skeleton label="Loading the entry" shape="detail" rows={6} slow={slow} />}
      </Screen>
    );
  }
  const item = context.catalog.entries.find((candidate) => candidate.id === id) ?? null;
  if (item === null) {
    return (
      <Screen title="Plugin" back={back}>
        <EmptyState title="This item is not in the catalog" icon="search" headingLevel={2} action={{ label, onPress: props.onBack }}>
          <Text tone="muted">The repository does not list it. It may have been renamed or removed.</Text>
        </EmptyState>
      </Screen>
    );
  }
  return <Loaded {...props} item={item} />;
}

function Loaded(props: DetailProps & { item: CatalogItem }) {
  const { item, context } = props;
  const picked = chosenOf(item, props.version);
  const offer = context.offerOf(item);
  const name = shownName(item.id, item.tier);
  const back = { label: props.market ? "Marketplace" : BACK, onPress: props.onBack };
  if (!picked) {
    return (
      <Screen title={name} subtitle={item.title} back={back}>
        <EmptyState title="This entry has no version" icon="info" headingLevel={2}>
          <Text tone="muted">The repository lists it without a version, so there is nothing to install.</Text>
        </EmptyState>
      </Screen>
    );
  }
  const { row, missing } = picked;
  const clickable = isClickable(offer);
  const { market } = props;
  return (
    <Screen title={name} subtitle={item.title} back={back} aside={market ? <MarketAside context={context} item={item} version={row.version} offer={offer} market={market} /> : undefined}>
      <Stack gap={4}>
        {missing ? (
          <Notice tone="warning" title={`Version ${missing} is not in the catalog`}>
            {`${name} has no such version, so the latest, ${item.latest}, is shown.`}
          </Notice>
        ) : null}
        {market && context.jobs[item.id] ? <JobStrip item={item} job={context.jobs[item.id]!} context={context} /> : null}
        <Columns
          ratio="2:1"
          // Another version is another README: the key asks for it again and drops an answer that comes late.
          main={<About key={row.version} {...props} name={name} version={row.version} offer={offer} clickable={clickable} why={market && offer.state === "command" && offer.reason === NO_TERMINAL ? offer.reason : null} />}
          side={
            market ? (
              <Stack gap={4}>
                <Card title="What it adds" headingLevel={2}>
                  <Adds item={item} onOpen={(to) => market.navigate(to)} />
                </Card>
                <Facts item={item} row={row} source />
              </Stack>
            ) : (
              <Side {...props} row={row} clickable={clickable} pair={offer.state === "pair"} pin={offer.state === "click"} reason={"reason" in offer ? offer.reason : null} />
            )
          }
        />
      </Stack>
      {context.dialog}
    </Screen>
  );
}

/** The left column: what one version of the item is, in the words and the pictures of its author. */
function About({ item, context, api, now, name, version, offer, clickable, why, market }: Omit<DetailProps, "version"> & { item: CatalogItem; name: string; version: string; offer: Offer; clickable: boolean; why: string | null }) {
  const entry = useResource((signal) => api.entry(item.id, { version, signal }), { now });
  const [shot, setShot] = useState(0);
  const { data } = entry.state;
  const written = data?.description ?? null;
  const tree = useMemo(
    () => (written === null || written.trim() === "" ? null : parseReadme(written, [item.name, item.title, name, slugOf(item.id), item.id])),
    [written, item.name, item.title, item.id, name],
  );
  // The catalog's pictures and the README's have one path in the repository, each at its own revision.
  const pathOf = (url: string) => assetParts(url)?.[2] ?? url;
  const placed = new Set(tree ? placedPictures(tree, data?.readme?.pictures ?? []).map((picture) => pathOf(picture.url)) : []);
  const pictures: (ShotItem & { url: string })[] = [
    ...(item.cover ? [{ id: "cover", name: "Cover", alt: item.cover.alt || `The cover of ${item.title}`, url: item.cover.url }] : []),
    ...(data?.screenshots ?? []).map((image, at) => ({ id: `shot-${at + 1}`, name: `Screenshot ${at + 1}`, alt: image.alt, url: image.url })),
  ].filter((picture) => !placed.has(pathOf(picture.url)));
  const at = Math.min(shot, Math.max(0, pictures.length - 1));
  // Without a README nobody knows what the change log says, so the page does not say there is none.
  const logged = data !== null && (data.readme?.state ?? "ready") === "ready";
  return (
    <Stack gap={5}>
      <Stack gap={3}>
        <Stack direction="row" gap={2} align="center" wrap>
          <OwnerBadge tier={item.tier} />
          <KindChip kind={pluginKindOf(item)} />
          <Standing item={item} broken={context.broken.has(item.id)} />
        </Stack>
        {item.summary ? <Text>{item.summary}</Text> : null}
      </Stack>
      <Readme entry={entry} tree={tree} version={version} />
      {pictures.length > 0 ? (
        <ShotViewer
          label={`Pictures of ${name}`}
          items={pictures}
          active={at}
          onSelect={setShot}
          main={<Cover url={pictures[at]?.url ?? null} alt={pictures[at]?.alt ?? ""} size="hero" />}
          thumb={(_one, index) => <Cover url={pictures[index]?.url ?? null} alt={pictures[index]?.alt ?? ""} size="shot" />}
        />
      ) : item.cover === null && entry.state.status !== "loading" && !data?.screenshots?.length ? (
        // Only once the entry is read: one with screenshots and no cover shows no tile for a moment.
        <EntryTile item={item} size="hero" />
      ) : null}
      {pluginKindOf(item) === "profile" ? <ProfileFacts item={item} read={api.profiles} now={now} /> : null}
      {pluginKindOf(item) === "execution-profile" ? <ExecutionRules name={name} entry={entry.state} rules={data?.execution_profile?.rules ?? null} /> : null}
      <Stack gap={2}>
        <Heading level={2}>How to install</Heading>
        {knownKindOf(item) === null ? (
          <Text>{UNKNOWN_KIND}</Text>
        ) : (
          <InstallMethod lines={entryLines(item, version, offer, data?.recipe ?? null)} clickable={clickable} why={why} copied={context.copied} onCopy={context.onCopy} />
        )}
      </Stack>
      {data?.recipe ? <Recipe item={item} recipe={data.recipe} /> : null}
      {logged ? <ChangeLog item={item} entry={data} version={version} /> : null}
      {market ? <Versions item={item} context={context} market={market} clickable={clickable} /> : null}
      <Needs item={item} needs={data?.needs ?? null} />
    </Stack>
  );
}

const STANDING_TEXT = (item: CatalogItem): Record<ItemStatus, { label: string; tone: "success" | "info" | "default" | "warning" | "danger" | "muted"; icon?: IconName; dot?: true }> => ({
  built_in: { label: "Built in", tone: "muted", icon: "layers" },
  not_installed: { label: "Not installed", tone: "muted" },
  broken: { label: "Does not load", tone: "danger", icon: "alert" },
  current: { label: `Installed ${item.current ?? ""}`, tone: "success", dot: true },
  update: { label: `Update available (to ${item.latest})`, tone: "info", icon: "arrowUp" },
  pinned: { label: `Pinned (at ${item.current ?? ""})`, tone: "default", icon: "pin" },
  yanked: { label: "Withdrawn", tone: "warning", icon: "alert" },
});

function Standing({ item, broken }: { item: CatalogItem; broken: boolean }) {
  const status = statusOf(item, broken);
  const { label, tone, icon, dot } = STANDING_TEXT(item)[status];
  return (
    <>
      <Badge label={label} tone={tone} icon={icon} dot={dot} />
      {status === "not_installed" && isWithdrawn(item) ? <WithdrawnBadge /> : null}
    </>
  );
}

function Side(props: DetailProps & { item: CatalogItem; row: CatalogVersion; clickable: boolean; pair: boolean; pin: boolean; reason: string | null }) {
  const { item, row, context, clickable } = props;
  const job = context.jobs[item.id];
  const action = actionFor(item, row.version);
  const pinnedUpdate = item.pinned && action === "update" && item.current !== null && compareVersions(row.version, item.current) > 0;
  const name = shownName(item.id, item.tier);
  return (
    <Stack gap={4}>
      <Card title="Install this entry" headingLevel={2}>
        <Stack gap={3}>
          <Stack direction="row" gap={2} align="center" wrap>
            <Standing item={item} broken={context.broken.has(item.id)} />
          </Stack>
          {row.built_in !== null ? (
            <Text tone="muted">Part of vth. Nothing to install.</Text>
          ) : (
            <>
              <Select label="Version" value={row.version} options={versionOptions(item, row.version)} onChange={props.onVersion} />
              <Released item={item} version={row.version} />
              {row.yanked ? (
                <Notice tone="warning" title="Withdrawn version">
                  The author withdrew this version. Install it only if you know why.
                </Notice>
              ) : null}
              {!clickable ? (
                <Text size="sm" tone="muted">
                  {props.reason ?? ""}
                </Text>
              ) : job ? (
                <JobStrip item={item} job={job} context={context} />
              ) : (
                <Stack gap={2}>
                  {action ? (
                    <Button
                      fill
                      variant={row.yanked ? "secondary" : "primary"}
                      label={!item.installed && isWithdrawn(item) && row.version === item.latest ? INSTALL_WITHDRAWN : `${LABEL[action]} ${row.version}${row.yanked ? " (withdrawn)" : ""}`}
                      context={name}
                      disabled={pinnedUpdate}
                      onPress={() => context.onChange(action, item, row.version)}
                    />
                  ) : context.broken.has(item.id) && item.kind === "js" ? (
                    <Button fill variant="secondary" label="Install again" context={name} onPress={() => context.onChange("install", item, row.version)} />
                  ) : (
                    <Text size="sm" tone="muted">{`Version ${item.current ?? ""} is installed.`}</Text>
                  )}
                  {pinnedUpdate ? <Text size="sm" tone="muted">{`Pinned at ${item.current ?? ""}: unpin it to update.`}</Text> : null}
                  {props.pair ? <Text size="sm" tone="muted">{PAIR_FIRST}</Text> : null}
                  {item.installed ? (
                    <Stack direction="row" gap={2} wrap>
                      {props.pin ? (
                        <Button variant="secondary" size="sm" icon="pin" label={item.pinned ? "Unpin" : "Pin"} context={name} busy={context.pinning === item.id} onPress={() => context.onPin(item, !item.pinned)} />
                      ) : null}
                      <Button variant="secondary" size="sm" icon="trash" label="Remove" context={name} onPress={() => context.onChange("remove", item, null)} />
                    </Stack>
                  ) : null}
                </Stack>
              )}
            </>
          )}
        </Stack>
      </Card>
      <Facts item={item} row={row} />
    </Stack>
  );
}

/** A change of this item that runs (its step, its bar and the last line of its log, so a download says how far it is)
 * or ended after its modal was closed. */
function JobStrip({ item, job, context }: { item: CatalogItem; job: Job; context: PluginsContext }) {
  if (job.state !== "running") {
    return <Strip item={item} job={job} onChange={context.onChange} onDismissJob={context.onDismissJob} />;
  }
  const last = job.log?.at(-1);
  return (
    <Stack gap={1}>
      <Text weight="medium" announce>
        {stripText(job)}
      </Text>
      <ProgressBar label={`Progress of ${shownName(item.id, item.tier)}`} value={(job.percent ?? 0) / 100} />
      {last ? (
        <Text size="sm" tone="muted" verbatim>
          {last}
        </Text>
      ) : null}
    </Stack>
  );
}

/** The day the version shown came out, beside the version menu; nothing when the repository does not say. */
function Released({ item, version }: { item: CatalogItem; version: string }) {
  const at = releasedAt(item, version);
  return at === null ? null : <Text size="sm" tone="muted">{`Released ${formatDate(at)}`}</Text>;
}

/** The one button split from the version menu and the day the version shown came out, and Pin and Remove once it is
 * installed. */
function MarketAside({ context, item, version, offer, market }: { context: PluginsContext; item: CatalogItem; version: string; offer: Offer; market: MarketPlace }) {
  const name = shownName(item.id, item.tier);
  if (context.jobs[item.id]?.state === "running") {
    return null;
  }
  return (
    <Stack direction="row" gap={2} align="center">
      <CardActions item={item} address={market.address} context={context} navigate={market.navigate} onToggleYanked={market.onToggleYanked} onOpen={market.onOpen} />
      <Released item={item} version={version} />
      {item.installed && offer.state === "click" ? (
        <Button variant="ghost" size="sm" label={item.pinned ? "Unpin" : "Pin"} context={name} busy={context.pinning === item.id} onPress={() => context.onPin(item, !item.pinned)} />
      ) : null}
      {item.installed && isClickable(offer) ? <Button variant="ghost" size="sm" label="Remove" context={name} onPress={() => context.onChange("remove", item, null)} /> : null}
    </Stack>
  );
}

/** What installing it puts in the app: a page's own address, or the list it is added to. */
function Adds({ item, onOpen }: { item: CatalogItem; onOpen: (address: string) => void }) {
  const landing = addedTo(item);
  const line = addsText(item.kind);
  if (item.kind === "js" && landing) {
    return (
      <Stack gap={2} align="start">
        <Stack direction="row" gap={2} align="center">
          <Icon name="monitor" size={16} />
          <Text>{`${line ?? ""}: ${item.title}.`}</Text>
        </Stack>
        <Text variant="mono" size="sm" tone="muted" verbatim>
          {landing.address}
        </Text>
        {item.installed ? <Button variant="secondary" size="sm" label={landing.open} context={item.title} onPress={() => onOpen(landing.address)} /> : null}
      </Stack>
    );
  }
  const kind = knownKindOf(item);
  const text = kind === null ? UNKNOWN_KIND : {
    profile: "A market profile: the trading rules of a market. It is added to Profiles.",
    "execution-profile": "An execution profile: the rules for how an order is worked, such as its timing, price and size. It is one file and runs no code.",
    harness: "A chat harness: the code that starts one agent program on this PC, offered where a chat or an agent picks its harness.",
    dataset: "A dataset: bars you can use in a backtest. It is added to Datasets.",
    execution: "An execution algorithm: a way to place a parent order, offered on an order and on a strategy.",
    connector: "A connector: the code that reaches one venue, offered where a connection is added.",
    page: "A page: a plugin with a page of its own.",
  }[kind];
  return (
    <Stack gap={2} align="start">
      <Text>{text}</Text>
      {landing && item.installed ? <Button variant="secondary" size="sm" label={landing.open} context={item.title} onPress={() => onOpen(landing.address)} /> : null}
    </Stack>
  );
}

const ROW_BUTTON = { install: "Install", update: "Update", use: "Roll back", remove: "Remove" } as const;

/** The word on a version's button: an older version than the installed one is a roll back. */
export function rowButton(item: CatalogItem, choice: VersionChoice): string | null {
  if (choice.action === null) {
    return null;
  }
  const older = item.installed && item.current !== null && compareVersions(choice.version, item.current) < 0;
  return older ? "Roll back" : ROW_BUTTON[choice.action];
}

/** The versions, newest first, each with what a click does; the withdrawn ones only when asked. */
function Versions({ item, context, market, clickable }: { item: CatalogItem; context: PluginsContext; market: MarketPlace; clickable: boolean }) {
  const name = shownName(item.id, item.tier);
  const { yanked } = market.address;
  const busy = context.jobs[item.id]?.state === "running";
  const columns: Column<VersionChoice>[] = [
    {
      key: "version",
      header: "Version",
      primary: true,
      cell: (row) => (
        <Text variant="number" tone={row.yanked ? "muted" : undefined}>
          {row.version}
        </Text>
      ),
    },
    {
      key: "state",
      header: "State",
      cell: (row) => (row.hint === null ? null : <Badge label={row.hint} tone={row.yanked ? "warning" : row.version === item.current ? "success" : "default"} dot={row.version === item.current} />),
    },
    {
      key: "released",
      header: "Released",
      cell: (row) => {
        const at = releasedAt(item, row.version);
        return at === null ? null : <Text variant="number" tone="muted">{formatDate(at)}</Text>;
      },
    },
    {
      key: "action",
      header: "Action",
      cell: (row) => {
        const label = clickable && !busy ? rowButton(item, row) : null;
        return label && row.action ? <Button variant="secondary" size="sm" label={label} context={`${name} ${row.version}`} onPress={() => context.onChange(row.action!, item, row.version)} /> : null;
      },
    },
  ];
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="center" justify="between">
        <Heading level={2}>Versions</Heading>
        {hasYanked(item) ? <Button variant="ghost" size="sm" label={yanked ? "Hide yanked" : "Show yanked"} pressed={yanked} onPress={market.onToggleYanked} /> : null}
      </Stack>
      <Table label={`Versions of ${name}`} columns={columns} rows={versionChoices(item, yanked)} rowKey={(row) => row.version} dense />
    </Stack>
  );
}

/** `source`: say who stands behind it, as the marketplace does. */
function Facts({ item, row, source = false }: { item: CatalogItem; row: CatalogVersion; source?: boolean }) {
  return (
    <Card title="Facts" headingLevel={2}>
      <KeyValue
        columns={1}
        items={[
          ...(source ? [{ label: "Source", value: item.tier === "official" ? "Official - EquitySI" : `Community, by ${ownerOf(item.id) ?? ""}` }] : []),
          {
            label: "Owner",
            value: (
              <Stack direction="row" gap={2} align="center" wrap>
                <Text variant="mono">{ownerOf(item.id) ?? ""}</Text>
                <OwnerBadge tier={item.tier} />
              </Stack>
            ),
          },
          { label: "License", value: item.license ?? "" },
          { label: "Latest", value: item.latest, mono: true },
          { label: "Installed", value: item.current ?? "Not installed", mono: item.current !== null },
          ...(row.commit === null ? [] : [{ label: "Commit", value: shortCommit(row.commit), mono: true }]),
          ...(item.support_url ? [{ label: "Support", value: <ExtLink address={item.support_url} label="Support" /> }] : []),
          ...(item.tags.length > 0
            ? [
                {
                  label: "Tags",
                  value: (
                    <Stack direction="row" gap={1} wrap>
                      {item.tags.map((tag) => (
                        <Badge key={tag} label={tag} tone="muted" quiet />
                      ))}
                    </Stack>
                  ),
                },
              ]
            : []),
        ]}
      />
    </Card>
  );
}

/** The row of `vth profiles list` that a catalog profile installed: the built-in market it names, else the file whose
 * plugin is this item. Null when this PC has none. */
export function profileRowOf(item: CatalogItem, rows: readonly (ProfileRow & ProfileSource)[]): (ProfileRow & ProfileSource) | null {
  const builtIn = item.versions.find((row) => row.built_in !== null)?.built_in ?? null;
  return rows.find((row) => (builtIn !== null ? row.builtin && row.id === builtIn : row.plugin === item.id)) ?? null;
}

const number = (value: number): string => value.toLocaleString("en-US", { maximumFractionDigits: 10 });

/** The fields of a profile's `profile.yaml` as this PC's installed file holds them (`vth profiles list`). */
export function profileFields(row: ProfileRow): { label: string; value: string; mono?: boolean }[] {
  const fields = row.profile;
  if (fields === null) {
    return [{ label: "Market", value: row.id, mono: true }];
  }
  return [
    { label: "Market", value: fields.market_id || row.id, mono: true },
    { label: "Kind", value: row.kind },
    ...(row.settlement_days === null ? [] : [{ label: "Settlement", value: `T+${row.settlement_days}` }]),
    { label: "Currency", value: fields.currency, mono: true },
    { label: "Time zone", value: fields.timezone, mono: true },
    { label: "Quantity step", value: number(fields.lot_size) },
    { label: "Smallest order", value: number(fields.min_qty) },
    { label: "Smallest value", value: number(fields.min_notional) },
    { label: "Price step", value: fields.tick_size === null ? "None" : number(fields.tick_size) },
    { label: "Taker fee", value: `${number(fields.taker_fee_bps)} bps` },
    { label: "Maker fee", value: `${number(fields.maker_fee_bps)} bps` },
    { label: "Short selling", value: fields.allow_short ? "Allowed" : "Not allowed" },
    { label: "Max leverage", value: `${number(fields.max_leverage)}x` },
  ];
}

/** A profile's fields, read from the profile file this PC installed from it; its change log is the Changelog below. */
function ProfileFacts({ item, read, now }: { item: CatalogItem; read: PluginsApi["profiles"] | undefined; now: () => string }) {
  const builtIn = item.versions.some((row) => row.built_in !== null);
  const rows = useResource((_signal) => (read && (item.installed || builtIn) ? read() : Promise.resolve([])), { now });
  const row = rows.state.data ? profileRowOf(item, rows.state.data) : null;
  return (
    <Stack gap={2}>
      <Heading level={2}>Profile</Heading>
      <Text size="sm" tone="muted">
        The fields of its profile.yaml, as the profile file on this PC holds them. The changelog below lists what each version changed.
      </Text>
      {rows.state.data === null && !rows.state.error ? <Skeleton label="Loading the profile" shape="text" rows={3} /> : null}
      {rows.state.error && !rows.state.data ? <ErrorNotice tone="warning" title="The profile did not load" error={rows.state.error} onRetry={rows.retry} /> : null}
      {rows.state.data && row === null ? (
        <Text tone="muted">{item.installed || builtIn ? "This PC has no profile file of it." : "Its fields show here once it is installed. The review before the install names its market."}</Text>
      ) : null}
      {row ? <KeyValue columns="auto" items={profileFields(row)} /> : null}
      {row && row.problems.length > 0 ? (
        <Notice tone="warning" title="The profile file does not load">
          {row.problems.map((problem) => `${problem.field}: ${problem.message}`).join("; ")}
        </Notice>
      ) : null}
    </Stack>
  );
}
