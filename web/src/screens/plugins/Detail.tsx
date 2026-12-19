import { useState } from "react";
import type { CatalogItem, CatalogVersion, PluginsApi } from "../../api/plugins";
import { Badge, Button, Card, Columns, EmptyState, Heading, KeyValue, Notice, Screen, Select, Skeleton, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "../overview/ErrorNotice";
import { useResource } from "../shared/resource";
import { permissionText } from "./change";
import { entryLines, InstallMethod } from "./InstallMethod";
import { actionFor, compareVersions, displayId, familyOf, isClickable, newestFirst, ownerOf, shortCommit, slugOf, statusOf, type ItemStatus } from "./model";
import { PAIR_FIRST } from "./pairing";
import type { PluginsContext } from "./Plugins";
import { KindChip, OwnerBadge, PluginId } from "./parts/Badges";
import { HostChips, IconLine } from "./parts/Hosts";
import { Cover, ShotViewer, type ShotItem } from "./parts/Pictures";
import { ExtLink, PlainText } from "./parts/Words";

// The detail of one catalog item (PLG-30, the PLG-29 design; `/plugins?item=<id>&version=<v>`). The left column says
// what it is (its pictures, the owner's badge, the kind, the id, the summary) and, directly under that, how it is
// installed: the command the click runs and the same thing by hand. Then the description and the changelog as plain
// text, and what it needs. The right column is the install card (one primary action by state and the version) and the
// facts. A kind that does not change by click here says why and keeps its command; nothing is a dead button.

export const DESCRIPTION_LIMIT = 8_000;
export const CHANGELOG_LIMIT = 20_000;

const BACK = "Back to the list";

export interface DetailProps {
  context: PluginsContext;
  api: Pick<PluginsApi, "entry">;
  id: string;
  /** The version the address names; null: the latest. */
  version: string | null;
  now: () => string;
  onBack: () => void;
  onVersion: (version: string) => void;
}

/** The version the page shows: the address's, else the latest. One the item does not have shows the latest and says so. */
export function chosenOf(item: CatalogItem, requested: string | null): { row: CatalogVersion; missing: string | null } | null {
  const asked = requested === null ? null : (item.versions.find((row) => row.version === requested) ?? null);
  const row = asked ?? item.versions.find((candidate) => candidate.version === item.latest) ?? item.versions[0] ?? null;
  return row ? { row, missing: requested !== null && asked === null ? requested : null } : null;
}

/** The version dropdown: newest first, a withdrawn one only when it is the one shown or the one installed. */
export function versionOptions(item: CatalogItem, chosen: string) {
  return newestFirst(item.versions)
    .filter((row) => !row.yanked || row.version === chosen || row.version === item.current)
    .map((row) => {
      const marks = [row.version === item.latest ? "Latest" : null, row.version === item.current ? "Installed" : null].filter((mark): mark is string => mark !== null);
      return { value: row.version, label: row.version, hint: row.yanked ? "Withdrawn" : marks.length === 2 ? "Latest, installed" : marks[0] };
    });
}

const LABEL = { install: "Install", update: "Update to", use: "Use", remove: "Remove" } as const;

export function Detail(props: DetailProps) {
  const { context, id } = props;
  const back = { label: BACK, onPress: props.onBack };
  if (context.catalog === null) {
    return (
      <Screen title="Plugin" back={back}>
        <Skeleton label="Loading the entry" shape="detail" rows={6} />
      </Screen>
    );
  }
  const item = context.catalog.entries.find((candidate) => candidate.id === id) ?? null;
  if (item === null) {
    return (
      <Screen title="Plugin" back={back}>
        <EmptyState title="This item is not in the catalog" icon="search" headingLevel={2} action={{ label: BACK, onPress: props.onBack }}>
          <Text tone="muted">The repository does not list it. It may have been renamed or removed.</Text>
        </EmptyState>
      </Screen>
    );
  }
  return <Loaded {...props} item={item} />;
}

function Loaded(props: DetailProps & { item: CatalogItem }) {
  const { item, context } = props;
  const text = useResource((signal) => props.api.entry(item.id, signal), { now: props.now });
  const [shot, setShot] = useState(0);
  const [open, setOpen] = useState({ description: false, changelog: false });
  const picked = chosenOf(item, props.version);
  const offer = context.offerOf(item);
  const back = { label: BACK, onPress: props.onBack };
  if (!picked) {
    return (
      <Screen title={item.title} back={back}>
        <EmptyState title="This entry has no version" icon="info" headingLevel={2}>
          <Text tone="muted">The repository lists it without a version, so there is nothing to install.</Text>
        </EmptyState>
      </Screen>
    );
  }
  const { row, missing } = picked;
  const lines = entryLines(item, row.version, offer);
  const clickable = isClickable(offer);
  const pictures: (ShotItem & { url: string | null })[] = [
    ...(item.cover ? [{ id: "cover", name: "Cover", alt: item.cover.alt || `The cover of ${item.title}`, url: item.cover.url }] : []),
    ...(text.state.data?.screenshots ?? []).map((image, at) => ({ id: `shot-${at + 1}`, name: `Screenshot ${at + 1}`, alt: image.alt, url: image.url })),
  ];
  const at = Math.min(shot, Math.max(0, pictures.length - 1));
  const description = text.state.data?.description ?? null;
  const changelog = text.state.data?.changelog ?? null;
  const main = (
    <Stack gap={5}>
      <Stack gap={3}>
        {pictures.length > 0 ? (
          <ShotViewer
            label={`Pictures of ${displayId(item.id)}`}
            items={pictures}
            active={at}
            onSelect={setShot}
            main={<Cover url={pictures[at]?.url ?? null} alt={pictures[at]?.alt ?? ""} size="hero" />}
            thumb={(_one, index) => <Cover url={pictures[index]?.url ?? null} alt={pictures[index]?.alt ?? ""} size="shot" />}
          />
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <OwnerBadge tier={item.tier} />
          <KindChip kind={item.kind} />
          <Standing item={item} broken={context.broken.has(item.id)} />
        </Stack>
        <Text variant="mono" size="lg">
          <PluginId owner={ownerOf(item.id)} name={slugOf(item.id)} />
        </Text>
        {item.summary ? <Text>{item.summary}</Text> : null}
      </Stack>
      <InstallMethod lines={lines} clickable={clickable} copied={context.copied} onCopy={context.onCopy} />
      {text.state.error && !text.state.data ? <ErrorNotice tone="warning" title="The description did not load" error={text.state.error} onRetry={text.retry} /> : null}
      <Stack gap={2}>
        <Heading level={2}>Description</Heading>
        <Text size="sm" tone="muted">{`Plain text, up to ${DESCRIPTION_LIMIT.toLocaleString("en-US")} characters. Nothing in it is run or linked.`}</Text>
        {text.state.data === null && !text.state.error ? <Skeleton label="Loading the description" shape="text" rows={3} /> : null}
        {text.state.data && description === null ? <Text tone="muted">The author wrote no description.</Text> : null}
        {description !== null ? (
          <PlainText label="Description" text={description} limit={DESCRIPTION_LIMIT} expanded={open.description} onToggle={() => setOpen({ ...open, description: !open.description })} />
        ) : null}
      </Stack>
      <Stack gap={2}>
        <Heading level={2}>Changelog</Heading>
        <Text size="sm" tone="muted">{`Plain text, up to ${CHANGELOG_LIMIT.toLocaleString("en-US")} characters in all.`}</Text>
        {text.state.data && changelog === null ? <Text tone="muted">The author wrote no changelog.</Text> : null}
        {changelog !== null ? (
          <PlainText label="Changelog" text={changelog} limit={CHANGELOG_LIMIT} expanded={open.changelog} onToggle={() => setOpen({ ...open, changelog: !open.changelog })} />
        ) : null}
      </Stack>
      <Needs item={item} />
    </Stack>
  );
  return (
    <Screen title={item.title} subtitle={displayId(item.id)} back={back}>
      <Stack gap={4}>
        {missing ? (
          <Notice tone="warning" title={`Version ${missing} is not in the catalog`}>
            {`${displayId(item.id)} has no such version, so the latest, ${item.latest}, is shown.`}
          </Notice>
        ) : null}
        <Columns ratio="2:1" main={main} side={<Side {...props} row={row} clickable={clickable} pair={offer.state === "pair"} pin={offer.state === "click"} reason={"reason" in offer ? offer.reason : null} />} />
      </Stack>
      {context.dialog}
    </Screen>
  );
}

const STANDING_TEXT = (item: CatalogItem): Record<ItemStatus, { label: string; tone: "success" | "info" | "default" | "warning" | "danger" | "muted" }> => ({
  built_in: { label: "Built in", tone: "default" },
  not_installed: { label: "Not installed", tone: "muted" },
  broken: { label: "Does not load", tone: "danger" },
  current: { label: `Installed ${item.current ?? ""}`, tone: "success" },
  update: { label: `Update available (to ${item.latest})`, tone: "info" },
  pinned: { label: `Pinned (at ${item.current ?? ""})`, tone: "default" },
  yanked: { label: "Withdrawn", tone: "warning" },
});

function Standing({ item, broken }: { item: CatalogItem; broken: boolean }) {
  const { label, tone } = STANDING_TEXT(item)[statusOf(item, broken)];
  return <Badge label={label} tone={tone} />;
}

/** What it needs, as the catalog line copies it from the latest manifest. The copy is optional, so an empty list is
 * not a promise of "nothing": the review before a change reads the version's own manifest and shows what it asks. */
function Needs({ item }: { item: CatalogItem }) {
  return (
    <Stack gap={3}>
      <Heading level={2}>What it needs</Heading>
      <Text size="sm" tone="muted">
        As the catalog lists it for the latest version. The review before a change shows what the chosen version asks for.
      </Text>
      <Stack gap={2}>
        <Heading level={3}>Connects to</Heading>
        {item.hosts.length === 0 ? <Text>The catalog lists no host.</Text> : <HostChips label={`${displayId(item.id)} connects to`} origins={item.hosts} stacked />}
      </Stack>
      {familyOf(item.kind) === "js" ? (
        <Stack gap={2}>
          <Heading level={3}>Permissions</Heading>
          {item.permissions.length === 0 ? <Text>The catalog lists no permission.</Text> : null}
          {item.permissions.map((permission) => (
            <Stack key={permission} gap={0}>
              <IconLine icon="check" tone="success">
                {permissionText(permission)}
              </IconLine>
              <Text variant="mono" tone="muted">
                {permission}
              </Text>
            </Stack>
          ))}
        </Stack>
      ) : null}
    </Stack>
  );
}

function Side(props: DetailProps & { item: CatalogItem; row: CatalogVersion; clickable: boolean; pair: boolean; pin: boolean; reason: string | null }) {
  const { item, row, context, clickable } = props;
  const job = context.jobs[item.id];
  const action = actionFor(item, row.version);
  const pinnedUpdate = item.pinned && action === "update" && item.current !== null && compareVersions(row.version, item.current) > 0;
  const name = displayId(item.id);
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
                <Stack gap={2} align="start">
                  <Text announce>{job.state === "running" ? "A change of this item is running." : job.state === "succeeded" ? "The change is done." : job.state === "cancelled" ? "The change was cancelled: nothing was changed." : `The change failed: ${job.error ?? ""}`}</Text>
                  {job.state === "running" ? null : <Button variant="ghost" size="sm" label="Dismiss" context={name} onPress={() => context.onDismissJob(item.id)} />}
                </Stack>
              ) : (
                <Stack gap={2}>
                  {action ? (
                    <Button
                      fill
                      variant={row.yanked ? "secondary" : "primary"}
                      label={`${LABEL[action]} ${row.version}${row.yanked ? " (withdrawn)" : ""}`}
                      context={name}
                      disabled={pinnedUpdate}
                      onPress={() => context.onChange(action, item, row.version)}
                    />
                  ) : context.broken.has(item.id) ? (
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
      <Card title="Facts" headingLevel={2}>
        <KeyValue
          columns={1}
          items={[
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
    </Stack>
  );
}
