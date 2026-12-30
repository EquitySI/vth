import { useState, type ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { Period } from "../../design/contract/researchHome";
import {
  Badge,
  Button,
  CodeView,
  Dialog,
  EmptyState,
  Menu,
  Notice,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Tabs,
  Text,
  TextField,
  type MenuGroup,
} from "../../design/primitives";
import { withPeriod } from "../../design/primitives/period";
import { ErrorText } from "../alphas/parts";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import type { AlphaPageData } from "./client";
import { ALPHA_NAME, PAGE_TABS, copyName, pageAddress, versionLabel, type PageTab, type PageVersion } from "./pageModel";

// The alpha page (`/research/alphas/:name`), PC only: its header, and under it the tabs. Results is the page (the latest
// backtest, its three curves and the runs of the alpha); Setup and Optimize are built by the route and mounted here; Code
// is the file, read only, with its checks. The tab is in the address. The header has the Version menu (the stored sources
// of `alphas versions`; an older one opens read only), and the More menu: Duplicate (`alphas duplicate`), Archive (`alphas archive`, after a confirm) and Copy id.

/** The run Run started was refused, or did not start: what the engine said. */
export interface RunRefusal {
  message: string;
  checks: string[];
}

export interface AlphaPageViewProps {
  /** The alpha asked for: the title while it loads. */
  name: string;
  state: ScreenState<AlphaPageData>;
  tab: PageTab;
  /** The body of the open tab. */
  body: ReactNode;
  running: { percent: number; label: string } | null;
  refusal: RunRefusal | null;
  /** The run Run repeats (`?from=<id>` of Run again), or null: Run takes the values the code declares. */
  again?: string | null | undefined;
  /** Why Run is off, in words; null when it can start. */
  block: string | null;
  /** The period of the runs table, which Paper keeps. */
  period?: Period | undefined;
  onTab: (tab: PageTab) => void;
  onRun: () => void;
  onMenu: (id: string) => void;
  onClearRefusal: () => void;
  /** `alphas duplicate NAME --to NEW`; the page then goes to the copy. A refusal is thrown and said in the dialog. */
  onDuplicate?: ((to: string) => Promise<void>) | undefined;
  /** `alphas archive NAME`; the page then goes back to the library. */
  onArchive?: (() => Promise<void>) | undefined;
  /** The stored source of an older version, read only. */
  onVersionSource?: ((hash: string) => Promise<string>) | undefined;
  onRetry: () => void;
  /** Go to an address of this app: a run, Compare, the library. */
  onAddress: (address: string) => void;
}

function menuOf(props: Pick<AlphaPageViewProps, "onDuplicate" | "onArchive">): MenuGroup[] {
  return [
    {
      id: "alpha",
      items: [
        ...(props.onDuplicate ? [{ id: "duplicate", label: "Duplicate", icon: "layers" as const }] : []),
        ...(props.onArchive ? [{ id: "archive", label: "Archive", icon: "trash" as const, danger: true }] : []),
        { id: "copy", label: "Copy id", icon: "copy" },
      ],
    },
  ];
}

/** The dialog the header opened: Duplicate with its new name, the Archive confirm, or an older version's source. */
type Opened =
  | { kind: "duplicate"; to: string; busy: boolean; error: string | null }
  | { kind: "archive"; busy: boolean; error: string | null }
  | { kind: "version"; version: PageVersion; source: string | null; error: string | null }
  | null;

/** What the subtitle says of who made the alpha: nothing when it is not known. */
const ownerText = (owner: AlphaPageData["alpha"]["owner"]): string[] =>
  owner ? [owner.kind === "agent" ? `owner agent ${owner.name ?? owner.id}` : "owner you"] : [];

const messageOf = (error: unknown) => (error instanceof Error ? error.message : "Cannot reach the PC.");

export function AlphaPageView(props: AlphaPageViewProps) {
  const { name, state, onRetry, onAddress } = props;
  if (state.status === "loading") {
    return (
      <Screen title={name} subtitle="Opening the alpha">
        <Stack gap={3}>
          <Skeleton label="Loading the header" shape="rows" rows={1} />
          <Skeleton label="Loading the metrics" shape="figures" />
          <Skeleton label="Loading the chart" shape="chart" slow={state.slow} />
          <Skeleton label="Loading the runs" shape="table" rows={5} />
        </Stack>
      </Screen>
    );
  }
  if (!state.data) {
    const missing = state.error?.code === "ALPHA_NOT_FOUND";
    return (
      <Screen title={name}>
        {missing ? (
          <EmptyState
            icon="search"
            title={`There is no alpha named ${name}`}
            action={{ label: "Back to the library", onPress: () => onAddress("/research/alphas") }}
            secondaryAction={{ label: "New alpha", onPress: () => onAddress("/research/alphas/new"), variant: "secondary" }}
          >
            <ErrorText error={state.error} />
          </EmptyState>
        ) : (
          <Notice
            tone="danger"
            title={`${name} did not load`}
            action={{ label: "Try again", onPress: onRetry }}
            secondaryAction={{ label: "Back to the library", onPress: () => onAddress("/research/alphas"), variant: "secondary" }}
          >
            <ErrorText error={state.error} />
          </Notice>
        )}
      </Screen>
    );
  }
  return <Page {...props} data={state.data} refreshing={state.stale && !state.error} stale={state.stale && state.error !== null} />;
}

function stateChip(data: AlphaPageData, running: boolean): { label: string; tone: "info" | "danger" | "success" | "default" } {
  if (running) {
    return { label: "Running", tone: "info" };
  }
  const newest = data.runs.find((run) => run.kind !== "optimization" && run.state !== "running");
  if (newest?.state === "failed") {
    return { label: "Last run failed", tone: "danger" };
  }
  return data.runs.some((run) => run.kind !== "optimization" && run.state === "succeeded") ? { label: "Backtested", tone: "success" } : { label: "Not run", tone: "default" };
}

function Page(props: AlphaPageViewProps & { data: AlphaPageData; refreshing: boolean; stale: boolean }) {
  const { data, tab, running } = props;
  const { alpha } = data;
  const now = useNow();
  const chip = stateChip(data, running !== null);
  const last = data.runs[0];
  const subtitle = [last ? `Last run ${last.id}, ${formatAgo(last.created, now)}` : "Never run", alpha.file ?? `alphas/${alpha.name}.py`, ...ownerText(alpha.owner)].join(", ");
  const [opened, setOpened] = useState<Opened>(null);
  const version = versionLabel(data.versions);

  const pick = (id: string) => {
    if (id === "duplicate") {
      setOpened({ kind: "duplicate", to: copyName(alpha.name), busy: false, error: null });
    } else if (id === "archive") {
      setOpened({ kind: "archive", busy: false, error: null });
    } else {
      props.onMenu(id);
    }
  };

  const pickVersion = (id: string) => {
    const found = data.versions.find((entry) => entry.id === id);
    if (!found || found.current || !props.onVersionSource) {
      return;
    }
    setOpened({ kind: "version", version: found, source: null, error: null });
    props.onVersionSource(found.id).then(
      (source) => setOpened((now) => (now?.kind === "version" && now.version.id === found.id ? { ...now, source } : now)),
      (error: unknown) => setOpened((now) => (now?.kind === "version" && now.version.id === found.id ? { ...now, error: messageOf(error) } : now)),
    );
  };

  const duplicate = (to: string) => {
    if (!props.onDuplicate) {
      return;
    }
    setOpened({ kind: "duplicate", to, busy: true, error: null });
    props.onDuplicate(to).then(
      () => setOpened(null),
      (error: unknown) => setOpened({ kind: "duplicate", to, busy: false, error: messageOf(error) }),
    );
  };

  const archive = () => {
    if (!props.onArchive) {
      return;
    }
    setOpened({ kind: "archive", busy: true, error: null });
    props.onArchive().then(
      () => setOpened(null),
      (error: unknown) => setOpened({ kind: "archive", busy: false, error: messageOf(error) }),
    );
  };

  return (
    <Screen
      title={alpha.name}
      subtitle={subtitle}
      aside={
        <>
          {props.refreshing ? <Spinner label="Updating the alpha" /> : null}
          <Button label="Run" icon="play" disabled={props.block !== null} busy={running !== null} onPress={props.onRun} />
          <Button label="Paper" icon="runs" variant="secondary" onPress={() => props.onAddress(props.period ? withPeriod("/research/runs?kind=paper", props.period) : "/research/runs?kind=paper")} />
          <Menu label="More about this alpha" icon="more" iconOnly look="button" groups={menuOf(props)} onPick={pick} align="end" />
        </>
      }
    >
      <Stack gap={3}>
        {props.stale ? (
          <Notice tone="warning" title="The alpha could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
            Showing what was read before.
          </Notice>
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          {version !== null ? (
            <Menu
              label="Version"
              text={version}
              look="button"
              groups={[
                {
                  id: "versions",
                  items: data.versions.map((entry) => ({
                    id: entry.id,
                    label: entry.label,
                    detail: `saved ${formatAgo(entry.saved, now)}${entry.origin ? `, ${entry.origin}` : ""}`,
                    checked: entry.current,
                    ...(entry.current ? { hint: "on disk" } : {}),
                  })),
                },
              ]}
              onPick={pickVersion}
            />
          ) : null}
          <Badge label={chip.label} tone={chip.tone} dot announce={running !== null} />
          {alpha.tags.map((tag) => (
            <Badge key={tag} label={tag} quiet verbatim />
          ))}
          {alpha.description !== "" ? <Text size="sm" tone="muted">{alpha.description}</Text> : null}
        </Stack>
        {props.block !== null && running === null ? <Text size="sm" tone="warning">{`Run is off. ${props.block}`}</Text> : null}
        {props.again ? (
          <Text size="sm" tone="muted">{`Run repeats run ${props.again}: its dataset, its days, its profile and its parameter values.`}</Text>
        ) : null}
        {props.refusal ? (
          <Notice
            tone="danger"
            title="The backtest did not start"
            action={{ label: "Open Setup", onPress: () => props.onAddress(pageAddress(alpha.name, "setup")), variant: "secondary" }}
            secondaryAction={{ label: "Dismiss", onPress: props.onClearRefusal, variant: "ghost" }}
          >
            <Stack gap={1}>
              <Text>{props.refusal.message}</Text>
              {props.refusal.checks.map((check) => (
                <Text key={check} size="sm" tone="muted">
                  {check}
                </Text>
              ))}
            </Stack>
          </Notice>
        ) : null}
        <Tabs label={`${alpha.name} pages`} tabs={PAGE_TABS} active={tab} onSelect={(id) => props.onTab(PAGE_TABS.find((candidate) => candidate.id === id)?.id ?? "results")}>
          {props.body}
        </Tabs>
      </Stack>
      {opened?.kind === "duplicate" ? (
        <DuplicateDialog name={alpha.name} to={opened.to} busy={opened.busy} error={opened.error} onChange={(to) => setOpened({ ...opened, to, error: null })} onDuplicate={duplicate} onClose={() => setOpened(null)} />
      ) : null}
      {opened?.kind === "archive" ? <ArchiveDialog name={alpha.name} busy={opened.busy} error={opened.error} onArchive={archive} onClose={() => setOpened(null)} /> : null}
      {opened?.kind === "version" ? <VersionDialog name={alpha.name} version={opened.version} source={opened.source} error={opened.error} onClose={() => setOpened(null)} /> : null}
    </Screen>
  );
}

function DuplicateDialog(props: { name: string; to: string; busy: boolean; error: string | null; onChange: (to: string) => void; onDuplicate: (to: string) => void; onClose: () => void }) {
  const { to } = props;
  const invalid = to !== "" && !ALPHA_NAME.test(to) ? "Use lower-case letters, digits and underscores, starting with a letter." : undefined;
  const ready = to !== "" && invalid === undefined && to !== props.name;
  return (
    <Dialog
      title={`Duplicate ${props.name}`}
      icon="layers"
      onClose={props.onClose}
      onCommit={ready && !props.busy ? () => props.onDuplicate(to) : undefined}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={props.onClose} />
          <Button label="Duplicate" icon="layers" busy={props.busy} disabled={!ready} onPress={() => props.onDuplicate(to)} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{`A copy of the file of ${props.name} under a new name. The copy has no runs of its own.`}</Text>
        <TextField label="New name" mono value={to} onChange={props.onChange} error={invalid} disabled={props.busy} />
        {props.error ? (
          <Text size="sm" tone="danger" announce>
            {props.error}
          </Text>
        ) : null}
      </Stack>
    </Dialog>
  );
}

function ArchiveDialog(props: { name: string; busy: boolean; error: string | null; onArchive: () => void; onClose: () => void }) {
  return (
    <Dialog
      title={`Archive ${props.name}?`}
      tone="danger"
      icon="trash"
      onClose={props.onClose}
      actions={
        <>
          <Button label="Cancel" variant="secondary" onPress={props.onClose} />
          <Button label="Archive" variant="danger" busy={props.busy} onPress={props.onArchive} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{`The file moves to alphas/.archive/ and ${props.name} leaves every list. Its runs and stored versions stay. Bring it back with vth alphas unarchive ${props.name}.`}</Text>
        {props.error ? (
          <Text size="sm" tone="danger" announce>
            {props.error}
          </Text>
        ) : null}
      </Stack>
    </Dialog>
  );
}

function VersionDialog(props: { name: string; version: PageVersion; source: string | null; error: string | null; onClose: () => void }) {
  const now = useNow();
  const { version } = props;
  return (
    <Dialog title={`${props.name} ${version.label}`} icon="file" size="wide" onClose={props.onClose} actions={<Button label="Close" variant="secondary" onPress={props.onClose} />}>
      <Stack gap={2}>
        <Text size="sm" tone="muted">{`Saved ${formatAgo(version.saved, now)}. This is a stored source, read only; the file on disk is another version.`}</Text>
        {props.error ? (
          <Text tone="danger" announce>
            {props.error}
          </Text>
        ) : props.source === null ? (
          <Skeleton label="Loading the source" shape="rows" rows={6} />
        ) : (
          <CodeView label={`Source of ${props.name} ${version.label}`} code={props.source} visibleLines={24} />
        )}
      </Stack>
    </Dialog>
  );
}
