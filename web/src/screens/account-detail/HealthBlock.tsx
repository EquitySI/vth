import type { ScreenState } from "../../design/contract/common";
import type { AccountHead, DoctorCheck } from "../../design/contract/connectors";
import { Badge, Button, Notice, ProgressBar, Stack, Steps, Table, Text, type StepItem } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { Block } from "./Block";
import { CHECK_NAMES, checkLabel, failedChecks } from "./format";
import type { HealthUi } from "./screen";

// The Health block of an account: what the last `connectors doctor KEY` found, a button that runs it again, and the
// account's own flags: its session, whether it is halted, whether it may trade. A check is OK or Not OK in words and with
// an icon (never colour alone), with its detail and, when it failed, what to do about it.

export interface HealthBlockProps {
  account: AccountHead | null;
  state: ScreenState<DoctorCheck[]>;
  ui: HealthUi;
  /** Left out (its connector is not installed), the checks are shown and not run from here. */
  onRun?: (() => void) | undefined;
  onRetry: () => void;
}

function minutesWords(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  return hours > 0 ? `${hours}h ${minutes % 60}m` : `${minutes}m`;
}

/** "Session expires in 3h 12m", "Session expired 12m ago", "Session has no end" or "No session". */
export function sessionWords(account: Pick<AccountHead, "session">, now: Date): { label: string; live: boolean } {
  const { present, expires_at: ends } = account.session;
  if (!present) {
    return { label: "No session", live: false };
  }
  if (ends === null) {
    return { label: "Session has no end", live: true };
  }
  const minutes = Math.round((Date.parse(ends) - now.getTime()) / 60_000);
  return minutes > 0 ? { label: `Session expires in ${minutesWords(minutes)}`, live: true } : { label: `Session expired ${minutesWords(-minutes)} ago`, live: false };
}

function Flags({ account }: { account: AccountHead }) {
  const session = sessionWords(account, useNow());
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Badge label={session.label} tone={session.live ? "success" : "warning"} icon={session.live ? "clock" : "lock"} />
      {account.halted ? <Badge label="Halted" tone="danger" icon="halt" /> : <Badge label="Not halted" tone="muted" icon="check" quiet />}
      {account.live_enabled ? <Badge label="Trading enabled" tone="success" icon="zap" /> : <Badge label="Trading off" tone="muted" icon="circle" quiet />}
    </Stack>
  );
}

function Checks({ checks }: { checks: readonly DoctorCheck[] }) {
  return (
    <Table
      label="Health checks"
      dense
      rows={checks}
      rowKey={(check) => check.name}
      columns={[
        { key: "name", header: "Check", primary: true, cell: (check: DoctorCheck) => <Text weight="medium">{checkLabel(check)}</Text> },
        { key: "result", header: "Result", cell: (check) => (check.ok ? <Badge label="OK" tone="success" icon="check" /> : <Badge label="Not OK" tone="danger" icon="alert" />) },
        { key: "detail", header: "Detail", cell: (check) => <Text size="sm" tone="muted">{check.detail}</Text> },
        { key: "fix", header: "What to do", cell: (check) => (check.ok ? <Text size="sm" tone="muted">None needed</Text> : <Text size="sm">{check.fix}</Text>) },
      ]}
    />
  );
}

/** The checks as they run: a bar, and each check waiting, running or done. The names are those of the last run, else the
 * ones every connector has, so a run that has more of them says so in the count only. */
function Running({ names, done, total }: { names: readonly string[]; done: number; total: number }) {
  const steps: StepItem[] = names.map((name, at) => ({ id: name, label: checkLabel({ name }), state: at < done ? "done" : at === done ? "running" : "waiting" }));
  return (
    <Stack gap={3}>
      {total > 0 ? <ProgressBar label={`Health check, ${done} of ${total} done`} value={done / total} /> : <Text tone="muted">Running the health checks of this account.</Text>}
      <Steps label="The checks that run" steps={steps} dense />
    </Stack>
  );
}

export function HealthBlock({ account, state, ui, onRun, onRetry }: HealthBlockProps) {
  const now = useNow();
  const checking = ui.phase === "checking";
  return (
    <Block
      title="Health"
      noun="the health checks"
      state={state}
      shape="rows"
      rows={4}
      onRetry={onRetry}
      actions={(checks) => (
        <Stack direction="row" gap={2} align="center" wrap>
          {checking || checks.length === 0 ? null : failedChecks(checks) > 0 ? (
            <Badge label={`${failedChecks(checks)} not OK`} tone="danger" icon="alert" />
          ) : (
            <Badge label="All OK" tone="success" icon="check" />
          )}
          {onRun ? <Button variant="secondary" size="sm" icon="refresh" label={checking ? "Checking..." : "Run health check"} busy={checking} disabled={checking} onPress={onRun} /> : null}
        </Stack>
      )}
    >
      {(checks) => (
        <Stack gap={3}>
          {account ? <Flags account={account} /> : null}
          {ui.phase === "failed" ? (
            <Notice tone="danger" title="The health check did not finish" action={onRun ? { label: "Run it again", onPress: onRun } : undefined}>
              {`${ui.error.message} The result below is the last one that finished.`}
            </Notice>
          ) : null}
          {ui.phase === "checking" ? (
            <Running names={checks.length > 0 ? checks.map((check) => check.name) : CHECK_NAMES} done={ui.done} total={ui.total} />
          ) : checks.length === 0 ? (
            <Text tone="muted">No checks yet. Run a health check to see whether this account can sign in, reach the venue and trade.</Text>
          ) : (
            <>
              <Checks checks={checks} />
              {state.fetched_at ? <Text size="sm" tone="muted">{`Checked ${formatAgo(state.fetched_at, now)}`}</Text> : null}
            </>
          )}
        </Stack>
      )}
    </Block>
  );
}
