import type { ReactNode } from "react";
import { knownKindOf, type CatalogItem, type ChangeAction } from "../../api/plugins";
import { shownName, shownParts } from "../../design/contract/pluginIds";
import { Badge, Button, CopyCode, Menu, ProgressBar, Stack, Table, Text, type Column, type MenuGroup } from "../../design/primitives";
import { doneTitle, STAGE_TEXT, stagesOf, stripText, type Job } from "./change";
import { factsOf, type InstalledItem } from "./installed";
import { cliLine, familyOf, hasYanked, isBuiltIn, isClickable, isWithdrawn, primaryOf, statusOf, UNKNOWN_KIND, versionChoices, type Offer } from "./model";
import { KindChip, OwnerBadge, PluginId, WithdrawnBadge } from "./parts/Badges";
import { hasPicture, PictureSlot } from "./parts/Pictures";

// The list of the Plugins page (PLG-15, the PLG-05 and PLG-29 designs; FINAL-7402): one dense table, one row per installed
// plugin. A row says what it is (title, shown name, the tier badge and the kind chip, the facts of its kind, the
// summary), what is installed, the latest, how it stands, and what a click does. A plugin that changes by click has Install or Update, the version menu
// (an older version is the roll back, Show yanked reveals the withdrawn ones) and Open, Pin and Remove; nothing changes
// before the review's own button. A kind that does not change by click here shows its command with Copy instead, and only
// what still works (Open), and so does a plugin that the catalog does not list. A press on the row, not on one of its buttons, opens the detail as its title does.

export interface PluginListProps {
  label: string;
  items: InstalledItem[];
  offerOf: (item: CatalogItem) => Offer;
  jobs: Readonly<Record<string, Job>>;
  showYanked: boolean;
  pinning: string | null;
  copied: string | null;
  /** The cover of a row (the catalog page draws it); none in a plain list. */
  cover?: ((item: CatalogItem) => ReactNode) | undefined;
  /** Open an item's detail; none: the title is plain text. */
  onDetail?: ((item: CatalogItem) => void) | undefined;
  onChange: (action: ChangeAction, item: CatalogItem, version: string | null) => void;
  onPin: (item: CatalogItem, pinned: boolean) => void;
  onToggleYanked: () => void;
  onOpen: (item: CatalogItem) => void;
  onCopy: (text: string) => void;
  onDismissJob: (id: string) => void;
  /** The installed plugins that do not load, by id, with why. */
  broken?: ReadonlyMap<string, string | null> | undefined;
}

const SHOW_YANKED = "show-yanked";

export function PluginList(props: PluginListProps) {
  const pictured = props.items.some(hasPicture);
  const columns: Column<InstalledItem>[] = [
    { key: "plugin", header: "Plugin", primary: true, cell: (item) => <Entry item={item} broken={props.broken?.has(item.id) ?? false} cover={props.cover} pictured={pictured} onDetail={props.onDetail} /> },
    {
      key: "installed",
      header: "Installed",
      share: 9,
      cell: (item) =>
        isBuiltIn(item) ? (
          <Text tone="muted" nowrap>
            Part of vth
          </Text>
        ) : item.current === null ? (
          <Text tone="muted" nowrap>
            Not installed
          </Text>
        ) : (
          <Stack direction="row" gap={2} align="center" wrap>
            <Text variant="number">{item.current}</Text>
            {item.included ? <Badge label="Included" tone="muted" quiet /> : null}
          </Stack>
        ),
    },
    {
      key: "latest",
      header: "Latest",
      share: 10,
      cell: (item) =>
        isBuiltIn(item) ? null : item.elsewhere ? (
          <Text tone="muted" nowrap>
            Not known
          </Text>
        ) : (
          <Stack direction="row" gap={2} align="center" wrap>
            <Text variant="number">{item.latest}</Text>
            {item.installed && item.current === item.latest ? <Badge label="Latest" tone="success" quiet /> : null}
          </Stack>
        ),
    },
    { key: "status", header: "Status", share: 18, cell: (item) => <Status item={item} broken={props.broken} /> },
    { key: "actions", header: "Actions", share: 24, cell: (item) => <Actions {...props} item={item} /> },
  ];
  return <Table label={props.label} columns={columns} rows={props.items} rowKey={(item) => item.id} dense onRowPress={props.onDetail ? (item) => (item.elsewhere ? undefined : props.onDetail?.(item)) : undefined} />;
}

function Entry({ item, broken, cover, pictured, onDetail }: { item: InstalledItem; broken: boolean; cover: PluginListProps["cover"]; pictured: boolean; onDetail: PluginListProps["onDetail"] }) {
  const facts = factsOf(item, broken);
  return (
    <Stack direction="row" gap={3} align="start">
      {cover ? <PictureSlot pictured={pictured}>{cover(item)}</PictureSlot> : null}
      <Stack gap={0} align="start">
        {onDetail && !item.elsewhere ? <Button variant="link" label={item.title} onPress={() => onDetail(item)} /> : <Text weight="medium">{item.title}</Text>}
        <Stack direction="row" gap={2} align="center" wrap>
          <Text variant="mono" size="sm">
            <PluginId {...shownParts(item.id, item.tier)} />
          </Text>
          <OwnerBadge tier={item.tier} />
          <KindChip kind={item.kind} />
        </Stack>
        {facts.length > 0 ? (
          <Stack gap={0}>
            {facts.map((fact) => (
              <Stack key={fact.label} direction="row" gap={1} align="baseline" wrap>
                <Text size="sm" tone="muted">
                  {fact.label}
                </Text>
                <Text size="sm" variant={fact.code ? "mono" : undefined} verbatim={fact.code}>
                  {fact.value}
                </Text>
              </Stack>
            ))}
          </Stack>
        ) : null}
        {item.summary ? (
          <Text size="sm" tone="muted">
            {item.summary}
          </Text>
        ) : null}
      </Stack>
    </Stack>
  );
}

function Status({ item, broken }: { item: InstalledItem; broken: PluginListProps["broken"] }) {
  const status = statusOf(item, broken?.has(item.id) ?? false);
  const why = broken?.get(item.id) ?? null;
  return (
    <Stack gap={1} align="start">
      {status === "broken" ? <Badge label="Does not load" tone="danger" icon="alert" /> : null}
      {status === "broken" && why ? (
        <Text size="sm" tone="danger">
          {why}
        </Text>
      ) : null}
      {status === "current" ? <Badge label={item.elsewhere ? "Installed" : "Up to date"} tone="success" dot /> : null}
      {status === "update" ? <Badge label={`Update available (to ${item.latest})`} tone="info" icon="arrowUp" /> : null}
      {status === "pinned" ? <Badge label={`Pinned (at ${item.current ?? ""})`} tone="default" icon="pin" /> : null}
      {status === "yanked" || (status === "not_installed" && isWithdrawn(item)) ? <WithdrawnBadge /> : null}
      {status === "not_installed" ? <Badge label="Not installed" tone="muted" /> : null}
      {status === "built_in" ? <Badge label="Built in" tone="muted" icon="layers" /> : null}
      {status === "yanked" ? <Text size="sm" tone="warning">{`The installed version ${item.current ?? ""} was withdrawn by its author.`}</Text> : null}
      {status === "pinned" && !item.elsewhere && item.current !== item.latest ? <Text size="sm" tone="muted">{`${item.latest} is available.`}</Text> : null}
    </Stack>
  );
}

function Actions(props: PluginListProps & { item: InstalledItem }) {
  const { item } = props;
  const job = props.jobs[item.id];
  const broken = props.broken?.has(item.id) ?? false;
  if (isBuiltIn(item)) {
    return (
      <Text size="sm" tone="muted">
        Built in, nothing to install
      </Text>
    );
  }
  if (job) {
    return <Strip {...props} job={job} />;
  }
  if (knownKindOf(item) === null) {
    return (
      <Text size="sm" tone="muted">
        {UNKNOWN_KIND}
      </Text>
    );
  }
  if (item.elsewhere) {
    return (
      <Stack gap={1} align="start">
        <Text size="sm" tone="muted">
          The catalog does not list it, so it changes only on a terminal.
        </Text>
        {opens(item, broken) ? <RowMenu {...props} changes={false} /> : null}
      </Stack>
    );
  }
  const offer = props.offerOf(item);
  if (!isClickable(offer)) {
    // No change control: the command a person types, with Copy, when there is something to install, and Open, which still
    // works. The page says why once, above the list.
    const todo = primaryOf(item, broken);
    const line = todo ? cliLine(item, todo.version) : null;
    return (
      <Stack gap={1}>
        {line ? <CopyCode label={`Install command for ${shownName(item.id, item.tier)}`} value={line} wrap copied={props.copied === line} onCopy={() => props.onCopy(line)} /> : null}
        {opens(item, broken) ? (
          <Stack direction="row" justify="end">
            <RowMenu {...props} changes={false} />
          </Stack>
        ) : null}
      </Stack>
    );
  }
  const primary = primaryOf(item, broken);
  return (
    <Stack gap={1} align="start">
      <Stack direction="row" gap={2} align="center" wrap>
        {primary ? (
          <Button
            variant={primary.tone}
            size="sm"
            label={primary.label}
            context={shownName(item.id, item.tier)}
            disabled={primary.off !== null}
            onPress={() => props.onChange(primary.action, item, primary.version)}
          />
        ) : null}
        <VersionMenu {...props} />
        {item.installed ? <RowMenu {...props} changes /> : null}
      </Stack>
      {primary?.off ? (
        <Text size="sm" tone="muted">
          {primary.off}
        </Text>
      ) : null}
    </Stack>
  );
}

/** The versions, newest first: the installed one is marked and cannot be chosen, an older one is the roll back. */
function VersionMenu({ item, showYanked, onChange, onToggleYanked }: PluginListProps & { item: CatalogItem }) {
  const choices = versionChoices(item, showYanked);
  const groups: MenuGroup[] = [
    {
      id: "versions",
      items: choices.map((choice) => ({
        id: choice.version,
        label: choice.version,
        hint: choice.hint ?? undefined,
        struck: choice.yanked,
        checked: choice.action === null ? true : undefined,
        disabled: choice.action === null,
        detail: choice.action === "use" ? "No download" : undefined,
      })),
    },
    ...(hasYanked(item) ? [{ id: "options", items: [{ id: SHOW_YANKED, label: "Show yanked", checked: showYanked }] }] : []),
  ];
  return (
    <Menu
      label={`Version of ${shownName(item.id, item.tier)}`}
      text="Version"
      groups={groups}
      onPick={(id) => {
        if (id === SHOW_YANKED) {
          onToggleYanked();
          return;
        }
        const choice = choices.find((candidate) => candidate.version === id);
        if (choice?.action) {
          onChange(choice.action, item, choice.version);
        }
      }}
    />
  );
}

/** Whether it has a tab of its own that loads. */
const opens = (item: CatalogItem, broken: boolean): boolean => item.installed && !broken && familyOf(item.kind) === "js";

/** Open (a JS plugin's own tab, when it loads), Pin or Unpin (one click, no review; a package, a profile or a dataset only on a
 * paired page) and Remove. A page that changes nothing by click (`changes`) keeps only Open. */
function RowMenu({ item, broken, pinning, offerOf, changes, onChange, onPin, onOpen }: PluginListProps & { item: CatalogItem; changes: boolean }) {
  const pin = offerOf(item).state === "click";
  const groups: MenuGroup[] = [
    ...(opens(item, broken?.has(item.id) ?? false) ? [{ id: "open", items: [{ id: "open", label: "Open", icon: "external" as const, detail: "Its own tab" }] }] : []),
    ...(changes
      ? [
          {
            id: "row",
            items: [
              ...(pin
                ? [{ id: "pin", label: item.pinned ? "Unpin" : "Pin", icon: "pin" as const, detail: item.pinned ? "Let it update again" : `Keep it at ${item.current ?? ""}`, disabled: pinning === item.id }]
                : []),
              { id: "remove", label: "Remove", icon: "trash" as const, danger: true },
            ],
          },
        ]
      : []),
  ];
  return (
    <Menu
      label={`More for ${shownName(item.id, item.tier)}`}
      iconOnly
      icon="more"
      look="ghost"
      groups={groups}
      onPick={(id) => {
        if (id === "open") {
          onOpen(item);
        } else if (id === "pin") {
          onPin(item, !item.pinned);
        } else {
          onChange("remove", item, null);
        }
      }}
    />
  );
}

/** A change that runs, ended or failed after its modal was closed: it stays in its row. */
export function Strip({ item, job, onChange, onDismissJob }: Pick<PluginListProps, "onChange" | "onDismissJob"> & { item: CatalogItem; job: Job }) {
  const name = shownName(item.id, item.tier);
  if (job.state === "running") {
    const stages = stagesOf(job);
    const at = stages.findIndex((stage) => stage.state === "running");
    return (
      <Stack gap={1}>
        <Text size="sm" announce>
          {stripText(job)}
        </Text>
        <ProgressBar label={`Progress of ${name}`} value={Math.max(0, at) / stages.length} />
      </Stack>
    );
  }
  if (job.state === "cancelled") {
    return (
      <Stack direction="row" gap={2} align="center" wrap>
        <Text size="sm" tone="muted" announce>
          Cancelled: nothing was changed.
        </Text>
        <Button variant="ghost" size="sm" label="Dismiss" context={name} onPress={() => onDismissJob(item.id)} />
      </Stack>
    );
  }
  if (job.state === "succeeded") {
    return (
      <Stack direction="row" gap={2} align="center" wrap>
        <Text tone="success" announce>
          {doneTitle({ action: job.request.action, id: item.id, kind: job.kind, tier: item.tier, version: job.request.version })}
        </Text>
        <Button variant="ghost" size="sm" label="Dismiss" context={name} onPress={() => onDismissJob(item.id)} />
      </Stack>
    );
  }
  return (
    <Stack gap={1} align="start">
      <Text size="sm" tone="danger" announce>
        {`Failed at ${job.stage ? STAGE_TEXT[job.stage] : "the first step"}: ${job.error ?? ""}`}
      </Text>
      <Stack direction="row" gap={2} wrap>
        <Button variant="secondary" size="sm" label="Try again" context={name} onPress={() => onChange(job.request.action, item, job.request.version)} />
        <Button variant="ghost" size="sm" label="Dismiss" context={name} onPress={() => onDismissJob(item.id)} />
      </Stack>
    </Stack>
  );
}
