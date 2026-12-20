import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { DetailTab, StrategyAccount, StrategyDiff, StrategyFit, StrategyHoldout, StrategyShow } from "../../design/contract/strategies";
import {
  Badge,
  Button,
  Card,
  Menu,
  Notice,
  ProgressBar,
  Screen,
  Select,
  Skeleton,
  Spinner,
  Stack,
  Tabs,
  Text,
} from "../../design/primitives";
import { dayText, environmentWord, methodName, versionName } from "../strategy-shared/words";
import { TABS, type DetailPlace } from "./address";
import { MembersTab } from "./MembersTab";
import { accountDetailText, headerLine, isBusy, venueAccounts, type DetailJob } from "./model";
import { RunsTab } from "./RunsTab";
import { VersionsTab } from "./VersionsTab";

// S-41: one version of a strategy in four views, and what can be done with it (Spec 16 section 18.38). A pure
// view; it is PC only, and the gallery also draws it narrow to check the layout.

export interface DetailData {
  show: StrategyShow;
  /** The version's fit run. */
  fit: StrategyFit;
  /** Its newest look. */
  holdout: StrategyHoldout | null;
  /** Of a reproduce that failed. */
  differences: string[] | null;
  /** The version's dataset, for the refit form. */
  dataset: { id: string; start: string; end: string };
}

export interface StrategyDetailViewProps {
  name: string;
  state: ScreenState<DetailData>;
  place: DetailPlace;
  /** Today, "YYYY-MM-DD". */
  today: string;
  /** The results view of the version's fit. */
  results: ReactNode;
  diff: ScreenState<StrategyDiff> | null;
  job: DetailJob | null;
  /** What an action of this page did. */
  note?: { title: string; text: string } | null | undefined;
  /** The accounts a version can be put on (`connectors accounts`); none: the Switch menu is off. */
  accounts: StrategyAccount[];
  /** The open dialog. */
  dialog?: ReactNode | undefined;
  onPlace: (next: Partial<DetailPlace>) => void;
  onReproduce: () => unknown;
  onRefit: () => void;
  /** Start a paper session of the version shown (`paper start --strategy NAME@V`, simulated). */
  onStartPaper?: (() => void) | undefined;
  /** `target` is the `assign` of the address: "NAME@V", "rollback" or "none". It opens the dialog; nothing is sent here. */
  onSwitch: (account: string, target: string) => void;
  onCancelJob: () => void;
  onDismissJob: () => void;
  onDismissNote: () => void;
  onRetry: () => void;
  onRetryDiff: () => void;
  onNavigate: (address: string) => void;
}

const TAB_WORD: Record<DetailTab, string> = { results: "Results", members: "Members", versions: "Versions", runs: "Runs" };

export function StrategyDetailView(props: StrategyDetailViewProps) {
  const { name, state, place, onNavigate, onRetry } = props;
  const back = { label: "Strategies", onPress: () => onNavigate("/research/strategies") };

  if (state.error?.code === "STRATEGY_NOT_FOUND") {
    return (
      <Screen title={name} back={back}>
        <Notice
          tone="danger"
          title="Strategy not found"
          action={{ label: "All strategies", onPress: back.onPress }}
          secondaryAction={place.version === null ? undefined : { label: "Show the newest version", onPress: () => props.onPlace({ version: null, compare: null }) }}
        >
          {state.error.message}
        </Notice>
      </Screen>
    );
  }
  if (state.status === "loading") {
    return (
      <Screen title={name} back={back}>
        <Stack gap={3}>
          <Skeleton label={`Loading ${name}`} slow={state.slow} shape="detail" rows={4} />
          <Skeleton label="Loading the results" shape="figures" />
          <Skeleton label="Loading the charts" shape="chart" />
        </Stack>
      </Screen>
    );
  }
  const data = state.data;
  if (!data) {
    return (
      <Screen title={name} back={back}>
        <Notice tone="danger" title="The strategy did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error?.message ?? "The server did not answer."}
        </Notice>
      </Screen>
    );
  }

  const { show } = data;
  const { version } = show;
  const ref = versionName(version.strategy, version.version);
  return (
    <Screen
      title={ref}
      subtitle={headerLine(version)}
      back={back}
      aside={
        <>
          {state.stale && !state.error ? <Spinner label={`Updating ${ref}`} /> : null}
          {show.due ? <Badge label="Refit due" tone="warning" icon="clock" /> : null}
        </>
      }
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title="The strategy could not be refreshed" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      <Actions {...props} data={data} />
      <JobStatus {...props} />
      {props.note ? (
        <Notice tone="success" title={props.note.title} action={{ label: "Dismiss", onPress: props.onDismissNote, variant: "ghost" }}>
          {props.note.text}
        </Notice>
      ) : null}
      {show.reproduced && !show.reproduced.ok ? (
        <Notice
          tone="danger"
          title={`${ref} did not reproduce on engine ${show.reproduced.engine_version}`}
          action={isBusy(props.job) ? undefined : { label: "Refit on this engine", onPress: props.onRefit }}
        >
          <Stack gap={1}>
            <Text>{`Reproduce ${show.reproduced.run} differs from what ${ref} pins:`}</Text>
            {(data.differences ?? []).map((difference) => (
              <Text key={difference} variant="mono" size="sm">{difference}</Text>
            ))}
            <Text size="sm" tone="muted">A new paper session or a switch to this version is refused until a reproduce passes.</Text>
          </Stack>
        </Notice>
      ) : null}
      <Tabs
        label={`Views of ${ref}`}
        tabs={TABS.map((tab) => ({
          id: tab,
          label: TAB_WORD[tab],
          count: tab === "members" ? version.members.length : tab === "versions" ? show.versions.length : undefined,
        }))}
        active={place.view}
        onSelect={(view) => props.onPlace({ view: view as DetailTab, compare: null, assign: null })}
      >
        {place.view === "results" ? props.results : null}
        {place.view === "members" ? <MembersTab version={version} fit={data.fit} /> : null}
        {place.view === "versions" ? (
          <VersionsTab
            show={show}
            today={props.today}
            compare={place.compare}
            diff={props.diff}
            onVersion={(number) => props.onPlace({ version: number === show.versions[0]?.version ? null : number, compare: null })}
            onCompare={(compare) => props.onPlace({ compare })}
            onRetryDiff={props.onRetryDiff}
          />
        ) : null}
        {place.view === "runs" ? <RunsTab show={show} onSwitch={props.onSwitch} onNavigate={onNavigate} /> : null}
      </Tabs>
      {props.dialog}
    </Screen>
  );
}

/** The version picker with what is known of a reproduce, then the actions. */
function Actions(props: StrategyDetailViewProps & { data: DetailData }) {
  const { show } = props.data;
  const { version, reproduced } = show;
  const newest = show.versions[0]?.version;
  const ref = versionName(version.strategy, version.version);
  const offered = venueAccounts(props.accounts, version.data);
  const busy = isBusy(props.job);
  return (
    <Stack direction="row" gap={3} align="center" justify="between" wrap>
      <Stack direction="row" gap={3} align="center" wrap>
        <Select
          inline
          label="Version"
          value={String(version.version)}
          options={show.versions.map((entry) => ({
            value: String(entry.version),
            label: `@${entry.version}${entry.version === newest ? ", newest" : ""}`,
            detail: `${dayText(entry.created)}, ${methodName(entry.method)}`,
          }))}
          onChange={(value) => props.onPlace({ version: Number(value) === newest ? null : Number(value), compare: null })}
        />
        <Text size="sm" tone="muted">
          {reproduced
            ? `${reproduced.ok ? "Reproduced" : "Did not reproduce"} ${dayText(reproduced.at)} on engine ${reproduced.engine_version}`
            : "Not reproduced yet"}
        </Text>
      </Stack>
      <Stack direction="row" gap={2} align="center" wrap>
        <Button label="Reproduce" context={ref} variant="secondary" disabled={busy} onPress={props.onReproduce} />
        <Button label="Refit" context={ref} variant="secondary" popup="dialog" disabled={busy} onPress={props.onRefit} />
        {props.onStartPaper ? <Button label="Start paper" context={`with ${ref}`} variant="secondary" popup="dialog" onPress={props.onStartPaper} /> : null}
        <Menu
          label="Switch an account"
          align="end"
          header={`Preview a switch to ${ref}. Nothing changes until you confirm.`}
          disabled={offered.length === 0}
          groups={[
            {
              id: "accounts",
              items: offered.map((account) => ({
                id: account.key,
                label: `${account.key}, ${environmentWord(account.environment)}`,
                detail: accountDetailText(account),
                disabled: account.strategy?.active?.name === version.strategy && account.strategy.active.version === version.version,
              })),
            },
          ]}
          onPick={(account) => props.onSwitch(account, ref)}
        />
      </Stack>
    </Stack>
  );
}

function JobStatus({ job, onCancelJob, onDismissJob, onReproduce, onRefit }: StrategyDetailViewProps) {
  if (!job) {
    return null;
  }
  const what = job.kind === "reproduce" ? `Reproducing ${job.ref}` : `Refitting ${job.ref}`;
  if (job.error) {
    return (
      <Notice
        tone="danger"
        title={job.kind === "reproduce" ? `The reproduce of ${job.ref} did not finish` : `The refit of ${job.ref} did not finish`}
        action={{ label: "Try again", onPress: job.kind === "reproduce" ? onReproduce : onRefit }}
        secondaryAction={{ label: "Dismiss", onPress: onDismissJob }}
      >
        {job.error.message}
      </Notice>
    );
  }
  const percent = job.job?.percent ?? null;
  return (
    <Card padding={3}>
      <Stack gap={2}>
        <Stack direction="row" gap={2} align="center" justify="between" wrap>
          <Text announce>{`${what}${percent === null ? "" : `, ${percent} %`}`}</Text>
          {job.job ? <Button label="Cancel" context={what} variant="secondary" size="sm" onPress={onCancelJob} /> : null}
        </Stack>
        <ProgressBar label={what} value={percent === null ? undefined : percent / 100} />
      </Stack>
    </Card>
  );
}
